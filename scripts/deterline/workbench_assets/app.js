/* Deterline 作者工作台 · 浏览器交互层（原生 JS，无框架、无 CDN）。
 * 依赖：window.DeterlineModel（/static/model.js）与本机 /api/*。
 * 所有写入 DOM 的文本一律走 textContent / createTextNode，避免 HTML 注入。 */
(function (root) {
  "use strict";

  var M = root.DeterlineModel;
  var V1_SCHEMA = "deterline.storyline/v1";
  var V2_SCHEMA = "deterline.storyline/v2";
  var PAGE_SIZE = 3;
  var TAB_ORDER = ["project", "form", "resources", "history", "visual", "export"];
  TAB_ORDER.splice(5, 0, "authoring");
  var VISUAL_PREFS_KEY = "deterline.workbench.visual.v1";
  var AUTHORING_PREFS_KEY = "deterline.workbench.authoring.v1";
  var AUTHORING_SCHEMA = "deterline.author-request/v1";
  var AUTHORING_MODULES = ["project", "localization", "assets"];
  var AUTHORING_ENDPOINT = "/api/authoring";
  var VISUAL_NS = "http://www.w3.org/2000/svg";
  var VISUAL_FALLBACK_META = {
    schema: "deterline.visual/v1",
    request_schema: "deterline.visual-request/v1",
    bundle_schema: "deterline.visual-bundle/v1",
    kinds: ["route", "room", "session", "text", "diff", "receipt", "bundle"],
    views: ["route", "room", "session", "text", "diff", "receipt"]
  };

  var state = {
    meta: null,
    project: {mode: "demo", target: null, name: null, active: null, writable: false},
    projectFiles: [],
    model: null,
    baselineText: "",
    cleanModelJson: null,
    baseSha: null,
    fileName: null,
    diskBound: false,
    unboundReason: "",
    lastValidation: null,
    latestExport: null,
    draftText: null,
    exportPending: false,
    exportTimer: null,
    exportSeq: 0,
    undoStack: [],
    redoStack: [],
    activeTab: "project",
    saving: false,
    conflict: null,
    migrationText: null,
    sectionSelected: null,
    sectionText: null,
    resources: {
      catalog: [],
      query: "",
      type: "all",
      page: 1,
      pageSize: PAGE_SIZE,
      selected: {},
      detailId: null,
      pageData: null,
      match: null
    },
    receipts: [],
    authoringMeta: null,
    authoring: {
      module: "project",
      op: "merge",
      ops: null,
      seq: 0,
      busy: false,
      lastResult: null,
      lastError: null,
      templateText: "",
      metaSource: ""
    },
    visual: {
      kind: "route",
      seq: 0,
      dirty: true,
      busy: false,
      lastView: null,
      lastKind: null,
      rawRequestText: "",
      renderMs: null,
      highlight: null,
      activeSvgId: 0,
      route: {
        start: "",
        goals: [],
        closedDoors: [],
        collapse: [],
        compareText: ""
      },
      room: {
        room: "",
        viewport: {x: "", y: "", w: "", h: ""},
        baseMap: null,
        selectedEntity: null,
        cursor: null,
        lastAlias: null
      },
      session: {
        npc: "",
        answer: "",
        room: "",
        loadCode: "",
        trace: [],
        traceBText: ""
      },
      text: {
        npc: "",
        language: "zh",
        font: "typer31_cjk",
        lineWidth: "",
        glyphChars: "",
        previewField: "prompt",
        activePreview: null
      },
      diff: {
        structuredText: "",
        expectedText: "",
        structuredBText: "",
        linksText: "",
        highlight: null
      },
      receipt: {
        receipts: [],
        sources: [],
        stage: "all"
      }
    }
  };

  /* ------------------------------------------------------------------ *
   * 基础工具
   * ------------------------------------------------------------------ */

  function byId(id) {
    return document.getElementById(id);
  }

  function clear(node) {
    if (!node) {
      return;
    }
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function appendChildren(node, children) {
    if (!children) {
      return;
    }
    if (!Array.isArray(children)) {
      children = [children];
    }
    children.forEach(function (child) {
      if (child === null || child === undefined) {
        return;
      }
      if (typeof child === "string") {
        node.appendChild(document.createTextNode(child));
      } else {
        node.appendChild(child);
      }
    });
  }

  function el(tag, opts, children) {
    var node = document.createElement(tag);
    opts = opts || {};
    if (opts.className) {
      node.className = opts.className;
    }
    if (opts.id) {
      node.id = opts.id;
    }
    if (opts.type) {
      node.type = opts.type;
    }
    if (opts.text !== undefined && opts.text !== null) {
      node.textContent = String(opts.text);
    }
    if (opts.value !== undefined && opts.value !== null) {
      node.value = String(opts.value);
    }
    if (opts.checked !== undefined) {
      node.checked = !!opts.checked;
    }
    if (opts.disabled !== undefined) {
      node.disabled = !!opts.disabled;
    }
    if (opts.hidden !== undefined) {
      node.hidden = !!opts.hidden;
    }
    if (opts.readOnly !== undefined) {
      node.readOnly = !!opts.readOnly;
    }
    if (opts.placeholder !== undefined) {
      node.placeholder = String(opts.placeholder);
    }
    if (opts.title !== undefined) {
      node.title = String(opts.title);
    }
    if (opts.min !== undefined) {
      node.setAttribute("min", String(opts.min));
    }
    if (opts.max !== undefined) {
      node.setAttribute("max", String(opts.max));
    }
    if (opts.step !== undefined) {
      node.setAttribute("step", String(opts.step));
    }
    if (opts.rows !== undefined) {
      node.setAttribute("rows", String(opts.rows));
    }
    if (opts.cols !== undefined) {
      node.setAttribute("cols", String(opts.cols));
    }
    if (opts.attrs) {
      Object.keys(opts.attrs).forEach(function (name) {
        if (opts.attrs[name] !== undefined && opts.attrs[name] !== null) {
          node.setAttribute(name, String(opts.attrs[name]));
        }
      });
    }
    if (opts.data) {
      Object.keys(opts.data).forEach(function (name) {
        node.dataset[name] = String(opts.data[name]);
      });
    }
    if (opts.on) {
      Object.keys(opts.on).forEach(function (eventName) {
        node.addEventListener(eventName, opts.on[eventName]);
      });
    }
    appendChildren(node, children);
    return node;
  }

  function setStatus(message, kind) {
    var area = byId("statusArea");
    if (!area) {
      return;
    }
    area.textContent = String(message === null || message === undefined ? "" : message);
    area.className = "status-area" + (kind ? " " + kind : "");
  }

  function showNetworkError(prefix, err) {
    var msg = err && err.message ? err.message : String(err);
    setStatus(prefix + "：" + msg, "error");
  }

  function readFileText(file) {
    if (!file) {
      return Promise.reject(new Error("没有可读取的文件"));
    }
    if (typeof file.text === "function") {
      return file.text();
    }
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () {
        resolve(String(reader.result || ""));
      };
      reader.onerror = function () {
        reject(new Error("读取文件失败"));
      };
      reader.readAsText(file, "utf-8");
    });
  }

  function copyText(text) {
    if (root.navigator && root.navigator.clipboard &&
        typeof root.navigator.clipboard.writeText === "function") {
      return root.navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "readonly");
      area.style.position = "fixed";
      area.style.left = "-9999px";
      document.body.appendChild(area);
      var ok = false;
      try {
        area.select();
        ok = document.execCommand("copy");
      } catch (err) {
        ok = false;
      }
      document.body.removeChild(area);
      if (ok) {
        resolve();
      } else {
        reject(new Error("复制失败：浏览器不支持剪贴板写入"));
      }
    });
  }

  function downloadText(filename, text, mime) {
    var blob = new Blob([text], {type: mime || "text/plain;charset=utf-8"});
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 0);
  }

  function formatSize(bytes) {
    var n = Number(bytes);
    if (!isFinite(n) || n < 0) {
      return "—";
    }
    if (n < 1024) {
      return n + " B";
    }
    if (n < 1024 * 1024) {
      return (n / 1024).toFixed(1) + " KB";
    }
    return (n / (1024 * 1024)).toFixed(1) + " MB";
  }

  function formatMtime(seconds) {
    var n = Number(seconds);
    if (!isFinite(n) || n <= 0) {
      return "—";
    }
    try {
      return new Date(n * 1000).toISOString().replace("T", " ").slice(0, 19);
    } catch (err) {
      return "—";
    }
  }

  function safeFileBase(name) {
    var text = name === null || name === undefined ? "" : String(name).trim();
    if (!text) {
      return "";
    }
    text = text.replace(/\.(ya?ml)$/i, "");
    text = text.replace(/[^A-Za-z0-9_.-]+/g, "_");
    return text.replace(/^_+|_+$/g, "");
  }

  function domId(text) {
    return String(text).replace(/[^A-Za-z0-9_-]/g, "-");
  }

  function captureFocus() {
    var active = document.activeElement;
    if (!active || active === document.body) {
      return null;
    }
    var key = active.getAttribute
      ? (active.getAttribute("data-focus-key") || active.id || active.getAttribute("data-path"))
      : null;
    if (!key) {
      return null;
    }
    var saved = {key: key, id: active.id || null, path: active.getAttribute ? active.getAttribute("data-path") : null, start: null, end: null};
    try {
      if (typeof active.selectionStart === "number") {
        saved.start = active.selectionStart;
        saved.end = active.selectionEnd;
      }
    } catch (err) {
      /* 非文本输入控件无 selectionStart */
    }
    return saved;
  }

  function locateFocus(saved) {
    if (!saved) {
      return null;
    }
    if (saved.id) {
      var byIdNode = document.getElementById(saved.id);
      if (byIdNode) {
        return byIdNode;
      }
    }
    var nodes = document.querySelectorAll("[data-focus-key]");
    var i;
    for (i = 0; i < nodes.length; i += 1) {
      if (nodes[i].getAttribute("data-focus-key") === saved.key) {
        return nodes[i];
      }
    }
    if (saved.path) {
      var pathNodes = document.querySelectorAll("[data-path]");
      for (i = 0; i < pathNodes.length; i += 1) {
        if (pathNodes[i].getAttribute("data-path") === saved.path) {
          return pathNodes[i];
        }
      }
    }
    return null;
  }

  function restoreFocus(saved) {
    var node = locateFocus(saved);
    if (!node) {
      return;
    }
    try {
      node.focus({preventScroll: true});
    } catch (err) {
      try {
        node.focus();
      } catch (err2) {
        /* ignore */
      }
    }
    if (saved.start !== null && saved.start !== undefined &&
        typeof node.setSelectionRange === "function") {
      try {
        node.setSelectionRange(saved.start, saved.end);
      } catch (err3) {
        /* ignore */
      }
    }
  }

  function isHiddenNode(node) {
    var current = node;
    while (current && current !== document.body) {
      if (current.hidden) {
        return true;
      }
      if (current.getAttribute && current.getAttribute("hidden") !== null) {
        return true;
      }
      current = current.parentNode;
    }
    return false;
  }

  function findControlByField(field) {
    if (!field) {
      return null;
    }
    var nodes = document.querySelectorAll("[data-path], [data-model-path]");
    var i;
    for (i = 0; i < nodes.length; i += 1) {
      if (isHiddenNode(nodes[i])) {
        continue;
      }
      if (nodes[i].getAttribute("data-path") === field ||
          nodes[i].getAttribute("data-model-path") === field) {
        return nodes[i];
      }
    }
    var prefix = field + ".";
    for (i = 0; i < nodes.length; i += 1) {
      if (isHiddenNode(nodes[i])) {
        continue;
      }
      var path = nodes[i].getAttribute("data-path") || "";
      if (path.indexOf(prefix) === 0) {
        return nodes[i];
      }
    }
    return null;
  }

  function applyFieldErrors(errors) {
    var nodes = document.querySelectorAll("[data-path], [data-model-path]");
    var i;
    for (i = 0; i < nodes.length; i += 1) {
      nodes[i].removeAttribute("aria-invalid");
    }
    if (!errors) {
      return;
    }
    errors.forEach(function (err) {
      if (!err || !err.field) {
        return;
      }
      var target = findControlByField(err.field);
      if (target) {
        target.setAttribute("aria-invalid", "true");
      }
    });
  }

  function appendErrorItem(container, err) {
    if (!container) {
      return;
    }
    var field = err && err.field ? String(err.field) : "";
    var code = err && err.code ? String(err.code) : "error";
    var item = el("div", {
      className: "error-item",
      attrs: {"tabindex": "0", "data-path": field, "data-code": code, "role": "listitem"}
    });
    item.appendChild(el("strong", {text: code + (field ? " · " + field : "")}));
    item.appendChild(el("p", {text: err && err.message ? err.message : "校验错误"}));
    function jump() {
      var target = findControlByField(field);
      if (target) {
        try {
          target.focus({preventScroll: true});
        } catch (e) {
          target.focus();
        }
        if (target.scrollIntoView) {
          target.scrollIntoView({block: "nearest"});
        }
      }
    }
    item.addEventListener("click", jump);
    item.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        jump();
      }
    });
    container.appendChild(item);
  }

  function renderWarningList(container, warnings) {
    if (!container) {
      return;
    }
    clear(container);
    (warnings || []).forEach(function (text) {
      container.appendChild(el("li", {text: text}));
    });
  }

  function renderDiffInto(container, leftText, rightText) {
    if (!container) {
      return;
    }
    clear(container);
    if (!M || typeof M.diffLines !== "function") {
      container.appendChild(el("div", {className: "diff-empty", text: "模型函数 diffLines 不可用"}));
      return;
    }
    var ops = M.diffLines(leftText === null || leftText === undefined ? "" : String(leftText),
      rightText === null || rightText === undefined ? "" : String(rightText));
    var changed = ops.some(function (op) {
      return op.type !== "same";
    });
    if (!changed) {
      container.appendChild(el("div", {className: "diff-empty", text: "两侧内容一致（无差异）"}));
      return;
    }
    ops.forEach(function (op) {
      var prefix = op.type === "add" ? "+ " : (op.type === "del" ? "- " : "  ");
      var line = el("div", {className: "diff-line " + op.type, text: prefix + op.text});
      line.setAttribute("data-op", op.type);
      if (op.type === "add") {
        line.setAttribute("data-new-line", String(op.newLine));
      } else if (op.type === "del") {
        line.setAttribute("data-old-line", String(op.oldLine));
      } else {
        line.setAttribute("data-old-line", String(op.oldLine));
        line.setAttribute("data-new-line", String(op.newLine));
      }
      container.appendChild(line);
    });
  }

  /* ------------------------------------------------------------------ *
   * API 调用
   * ------------------------------------------------------------------ */

  function apiCall(method, url, body, extraHeaders) {
    var headers = {"Accept": "application/json"};
    var payload = null;
    if (body !== undefined && body !== null) {
      payload = (typeof body === "string") ? body : JSON.stringify(body);
      headers["Content-Type"] = "application/json";
    }
    if (extraHeaders) {
      Object.keys(extraHeaders).forEach(function (key) {
        headers[key] = extraHeaders[key];
      });
    }
    return fetch(url, {
      method: method,
      headers: headers,
      body: payload,
      cache: "no-store"
    }).then(function (resp) {
      return resp.text().then(function (raw) {
        var data = null;
        try {
          data = raw ? JSON.parse(raw) : null;
        } catch (err) {
          data = null;
        }
        return {status: resp.status, ok: resp.ok, data: data, raw: raw};
      });
    });
  }

  function apiJson(method, url, body, extraHeaders) {
    return apiCall(method, url, body, extraHeaders).then(function (resp) {
      if (resp.status < 200 || resp.status >= 300) {
        var msg = resp.data && (resp.data.error || resp.data.message)
          ? (resp.data.error || resp.data.message)
          : ("HTTP " + resp.status);
        var err = new Error(msg);
        err.status = resp.status;
        err.data = resp.data;
        throw err;
      }
      if (resp.data === null || resp.data === undefined) {
        throw new Error("服务端返回了非 JSON 响应");
      }
      return resp.data;
    });
  }

  function validateTextApi(text) {
    return apiJson("POST", "/api/validate", {text: text});
  }

  function freshExport() {
    if (!state.model) {
      return Promise.reject(new Error("尚未载入模型"));
    }
    return apiJson("POST", "/api/export", {model: state.model}).then(function (data) {
      state.exportPending = false;
      state.latestExport = data;
      state.draftText = typeof data.text === "string" ? data.text : null;
      renderExportPanel();
      renderDraftDiff();
      updateDirty();
      if (!data.ok) {
        applyFieldErrors(data.errors || []);
      }
      return data;
    });
  }

  /* ------------------------------------------------------------------ *
   * 状态与校验展示
   * ------------------------------------------------------------------ */

  function isModelReadOnly() {
    return !state.model || state.model.schema !== V2_SCHEMA;
  }

  function canEdit() {
    return !!(state.model && state.model.schema === V2_SCHEMA);
  }

  function renderMigration(migration) {
    var panel = byId("v1MigrationPanel");
    if (!panel) {
      return;
    }
    if (!migration || !migration.available) {
      panel.hidden = true;
      state.migrationText = null;
      return;
    }
    panel.hidden = false;
    var notice = byId("migrationNotice");
    if (notice) {
      notice.textContent = Array.isArray(migration.notes)
        ? migration.notes.join(" ")
        : "";
    }
    renderWarningList(byId("migrationWarnings"), migration.warnings || []);
    var preview = byId("migrationPreview");
    if (preview) {
      preview.textContent = typeof migration.text === "string" ? migration.text : "";
    }
    state.migrationText = typeof migration.text === "string" ? migration.text : null;
  }

  function showValidation(result) {
    state.lastValidation = result || null;
    var summary = byId("validationSummary");
    var errorList = byId("errorList");
    var errors = result && Array.isArray(result.errors) ? result.errors : [];
    if (errorList) {
      clear(errorList);
      errors.forEach(function (err) {
        appendErrorItem(errorList, err);
      });
    }
    applyFieldErrors(errors);
    if (summary) {
      if (!result) {
        summary.textContent = "";
        summary.className = "validation-summary";
      } else if (result.ok) {
        summary.className = "validation-summary ok";
        var parts = ["校验通过", result.version || "?", result.schema || "—", "阶段 " + (result.stage || "—")];
        if (result.defn_sha256) {
          parts.push("sha256 " + String(result.defn_sha256).slice(0, 12) + "…");
        }
        if (result.read_only) {
          parts.push("只读");
        }
        summary.textContent = parts.join(" · ");
      } else {
        summary.className = "validation-summary error";
        summary.textContent = "校验失败 · 阶段 " + (result.stage || "?") +
          " · " + errors.length + " 个错误" +
          (result.defn_sha256 ? " · sha256 " + String(result.defn_sha256).slice(0, 12) + "…" : "");
      }
    }
    if (result && result.version === "v1" && result.migration) {
      renderMigration(result.migration);
    } else {
      renderMigration(null);
    }
  }

  function renderMeta() {
    var meta = state.meta;
    if (!meta) {
      return;
    }
    var tbody = null;
    var table = byId("formatTable");
    if (table) {
      tbody = table.querySelector("tbody");
    }
    if (tbody) {
      clear(tbody);
      (meta.formats || []).forEach(function (fmt) {
        var tr = el("tr");
        tr.appendChild(el("td", {text: fmt.version || "—"}));
        tr.appendChild(el("td", {text: fmt.schema || "（无）"}));
        tr.appendChild(el("td", {text: (fmt.label || fmt.mode || "—") + (fmt.mode ? "（" + fmt.mode + "）" : "")}));
        tr.appendChild(el("td", {text: fmt.note || ""}));
        tbody.appendChild(tr);
      });
    }
    var reqHost = byId("requirements");
    if (reqHost) {
      clear(reqHost);
      var labels = {
        utmt: "UTMT / 游戏构建",
        cjk: "CJK 中文组合",
        workbench: "本地工作台边界"
      };
      var requirements = meta.requirements || {};
      Object.keys(requirements).forEach(function (key) {
        var line = el("p", {className: "hint"});
        line.appendChild(el("strong", {text: (labels[key] || key) + "："}));
        line.appendChild(document.createTextNode(" " + requirements[key]));
        reqHost.appendChild(line);
      });
    }
    var limits = meta.limits || {};
    var pattern = byId("patchIdPattern");
    if (pattern) {
      pattern.textContent = limits.patch_id_pattern || "[a-z0-9][a-z0-9_]{2,63}";
    }
    var flagHint = byId("flagRangeHint");
    if (flagHint) {
      var range = Array.isArray(limits.v2_flag_range) ? limits.v2_flag_range : [0, 512];
      flagHint.textContent = "允许范围 " + range[0] + "–" + range[1] + "（v2 运行时边界；缺省 = 不声明）";
    }
    var flagInput = byId("fieldFlagId");
    if (flagInput && limits.v2_flag_range && limits.v2_flag_range.length === 2) {
      flagInput.setAttribute("min", String(limits.v2_flag_range[0]));
      flagInput.setAttribute("max", String(limits.v2_flag_range[1]));
    }
    var catalog = Array.isArray(meta.resource_catalog) ? meta.resource_catalog : [];
    state.resources.catalog = catalog;
    state.resources.page = 1;
  }

  function isDiskBound() {
    return !!(state.diskBound && state.fileName);
  }

  function unboundReasonText() {
    return state.unboundReason ||
      "当前模型未绑定磁盘文件（仅草稿）；写回前请先从工程文件列表打开目标文件";
  }

  function saveDisabledReason() {
    if (!state.model) {
      return "尚未载入模型，无法写回。";
    }
    if (!state.project || !state.project.writable) {
      return "demo 模式禁止写盘；请用 --value 打开定义文件或工程目录后重开工作台。";
    }
    if (isModelReadOnly()) {
      return "v1 定义只读，不能写回；请使用迁移预览或先在外部迁移为 v2。";
    }
    if (state.saving) {
      return "正在写回，请稍候…";
    }
    if (state.conflict) {
      return "存在写回冲突：请先选择保留我的草稿或载入磁盘版本。";
    }
    if (!isDiskBound()) {
      return unboundReasonText();
    }
    return "";
  }

  function renderProjectInfo() {
    var mode = state.project.mode || "demo";
    var target = state.project.target;
    var boundName = state.diskBound && state.fileName ? state.fileName : null;
    var fileName = boundName;
    var meta = state.meta || {};
    var modeLabel = ({
      demo: "demo（离线演示）",
      file: "file（单文件读写）",
      project: "project（工程目录读写）"
    })[mode] || mode;
    var fileLabel = fileName || (state.model ? "（未绑定草稿）" : "（未选择）");
    var status = byId("modeStatus");
    if (status) {
      status.textContent = "模式：" + modeLabel +
        " · 目标：" + (target || "—") +
        " · 当前文件：" + fileLabel +
        " · 工具版本：" + (meta.tool_version || "—");
    }
    var info = byId("projectInfo");
    if (info) {
      clear(info);
      function pair(term, value) {
        info.appendChild(el("dt", {text: term}));
        info.appendChild(el("dd", {text: value === null || value === undefined || value === "" ? "—" : String(value)}));
      }
      pair("模式", modeLabel);
      pair("目标", target || "（无）");
      pair("当前文件", fileLabel);
      pair("磁盘绑定", isDiskBound()
        ? ("已绑定 " + state.fileName)
        : (state.model ? unboundReasonText() : "未绑定（尚未载入模型）"));
      var writeLabel;
      if (!state.project.writable) {
        writeLabel = "否（离线演示不写盘）";
      } else {
        var reason = saveDisabledReason();
        writeLabel = reason ? ("否：" + reason) : "是（经事务层写回）";
      }
      pair("可写回", writeLabel);
      pair("工具版本", meta.tool_version || "—");
      pair("会话 schema", meta.session_schema || "—");
    }
    updateSaveButton();
  }

  function normalizeProject(project) {
    project = project || {};
    return {
      mode: project.mode || "demo",
      target: project.target !== undefined ? project.target : null,
      name: project.name !== undefined ? project.name : null,
      active: project.active !== undefined ? project.active : null,
      writable: !!project.writable
    };
  }

  function renderProjectFiles() {
    var list = byId("projectFiles");
    if (!list) {
      return;
    }
    clear(list);
    var files = state.projectFiles || [];
    if (!files.length) {
      var text = state.project.mode === "demo"
        ? "离线演示模式不读取本地文件；可点击「打开本地 YAML」或「载入演示示例」。"
        : "当前工程根目录没有可显示的普通文件。";
      list.appendChild(el("li", {className: "hint", text: text}));
      return;
    }
    files.forEach(function (entry) {
      var li = el("li");
      var button = el("button", {
        type: "button",
        className: "small-button secondary",
        text: entry.name,
        attrs: {"aria-label": "打开工程文件 " + entry.name}
      });
      button.addEventListener("click", function () {
        openServerFile(entry.name);
      });
      li.appendChild(button);
      if (state.diskBound && state.fileName === entry.name) {
        li.appendChild(el("span", {className: "file-meta", text: "（当前文件）"}));
      }
      li.appendChild(el("span", {
        className: "file-meta",
        text: formatSize(entry.size) + " · " + formatMtime(entry.mtime)
      }));
      list.appendChild(li);
    });
  }

  /* ------------------------------------------------------------------ *
   * 表单渲染
   * ------------------------------------------------------------------ */

  function fieldWrap(labelText, control, hintText) {
    var wrap = el("div", {className: "field"});
    var label = el("label", {text: labelText});
    if (control.id) {
      label.setAttribute("for", control.id);
    }
    wrap.appendChild(label);
    wrap.appendChild(control);
    if (hintText) {
      wrap.appendChild(el("p", {className: "field-hint", text: hintText}));
    }
    return wrap;
  }

  function checkboxWrap(labelText, control) {
    var wrap = el("div", {className: "field checkbox-field"});
    if (!control.id) {
      control.id = domId("cb-" + labelText + "-" + Math.random().toString(36).slice(2));
    }
    wrap.appendChild(control);
    var label = el("label", {text: labelText});
    label.setAttribute("for", control.id);
    wrap.appendChild(label);
    return wrap;
  }

  function getAtPath(target, path) {
    var parts = String(path).split(".");
    var current = target;
    for (var i = 0; i < parts.length; i += 1) {
      if (current === null || current === undefined || typeof current !== "object") {
        return undefined;
      }
      current = current[parts[i]];
    }
    return current;
  }

  function setAtPath(target, path, value) {
    var parts = String(path).split(".");
    var current = target;
    for (var i = 0; i < parts.length - 1; i += 1) {
      var key = parts[i];
      if (!current[key] || typeof current[key] !== "object" || Array.isArray(current[key])) {
        current[key] = {};
      }
      current = current[key];
    }
    var leaf = parts[parts.length - 1];
    if (value === undefined || value === null) {
      delete current[leaf];
    } else {
      current[leaf] = value;
    }
  }

  function parseInteger(raw) {
    var text = String(raw === null || raw === undefined ? "" : raw).trim();
    if (text === "") {
      return {empty: true, valid: true, value: null};
    }
    if (!/^-?\d+$/.test(text)) {
      return {empty: false, valid: false, value: null};
    }
    var num = Number(text);
    if (!isFinite(num) || Math.floor(num) !== num) {
      return {empty: false, valid: false, value: null};
    }
    return {empty: false, valid: true, value: num};
  }

  function applyValueEdit(path, value, label, coalesceKey, control) {
    if (!canEdit()) {
      return false;
    }
    var current = getAtPath(state.model, path);
    var normalized = (value === undefined) ? undefined : value;
    if (current === normalized) {
      if (control) {
        control.removeAttribute("aria-invalid");
      }
      return false;
    }
    var ok = applyEdit(label, function (draft) {
      setAtPath(draft, path, normalized);
    }, {coalesceKey: coalesceKey});
    if (ok && control) {
      control.removeAttribute("aria-invalid");
    }
    return ok;
  }

  function bindNumberControl(control, path, label, coalesceKey) {
    control.addEventListener("input", function () {
      if (!canEdit()) {
        return;
      }
      var parsed = parseInteger(control.value);
      if (!parsed.valid) {
        control.setAttribute("aria-invalid", "true");
        return;
      }
      var value = parsed.empty ? undefined : parsed.value;
      applyValueEdit(path, value, label, coalesceKey, control);
    });
  }

  function uniqueKey(base, existingObj) {
    existingObj = existingObj || {};
    if (!Object.prototype.hasOwnProperty.call(existingObj, base)) {
      return base;
    }
    var prefix = base.replace(/[0-9]+$/, "");
    var i = 1;
    while (Object.prototype.hasOwnProperty.call(existingObj, prefix + i)) {
      i += 1;
    }
    return prefix + i;
  }

  function nextCopyId(original, existingObj) {
    var base = (String(original) + "_copy").replace(/__+/g, "_");
    if (!/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(base)) {
      base = "npc_copy";
    }
    if (!Object.prototype.hasOwnProperty.call(existingObj, base)) {
      return base;
    }
    var i = 2;
    while (Object.prototype.hasOwnProperty.call(existingObj, base + i)) {
      i += 1;
    }
    var candidate = base + i;
    return candidate.length > 64 ? candidate.slice(0, 64) : candidate;
  }

  function defaultRoomName() {
    var catalog = state.resources.catalog || [];
    for (var i = 0; i < catalog.length; i += 1) {
      if (catalog[i] && catalog[i].type === "room") {
        return catalog[i].name || catalog[i].id || "room_demo_hall";
      }
    }
    return "room_demo_hall";
  }

  function defaultObjectName() {
    var catalog = state.resources.catalog || [];
    for (var i = 0; i < catalog.length; i += 1) {
      if (catalog[i] && catalog[i].id === "obj_npc_marker") {
        return catalog[i].name || "obj_npc_marker";
      }
    }
    for (var j = 0; j < catalog.length; j += 1) {
      if (catalog[j] && catalog[j].type === "object") {
        return catalog[j].name || catalog[j].id;
      }
    }
    return "obj_npc_marker";
  }

  function renderRoomsEditor() {
    var host = byId("roomsEditor");
    if (!host) {
      return;
    }
    clear(host);
    var rooms = (state.model && state.model.rooms) || {};
    var aliases = Object.keys(rooms);
    aliases.forEach(function (alias) {
      var row = el("div", {className: "editor-card room-row"});
      var aliasInput = el("input", {
        type: "text",
        value: alias,
        attrs: {
          "aria-label": "房间别名 " + alias,
          "data-focus-key": "room-alias:" + alias,
          "data-edit-label": "编辑房间别名"
        }
      });
      aliasInput.addEventListener("change", function () {
        if (!canEdit()) {
          aliasInput.value = alias;
          return;
        }
        var next = aliasInput.value.trim();
        if (next === alias) {
          return;
        }
        if (!/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(next)) {
          aliasInput.value = alias;
          setStatus("房间别名必须是标识符（[A-Za-z_][A-Za-z0-9_]{0,63}）。", "error");
          return;
        }
        if (Object.prototype.hasOwnProperty.call(state.model.rooms || {}, next)) {
          aliasInput.value = alias;
          setStatus("房间别名已存在：" + next, "error");
          return;
        }
        applyEdit("重命名房间别名 " + alias + " → " + next, function (draft) {
          if (!draft.rooms || !Object.prototype.hasOwnProperty.call(draft.rooms, alias)) {
            return;
          }
          var rebuilt = {};
          Object.keys(draft.rooms).forEach(function (key) {
            if (key === alias) {
              rebuilt[next] = draft.rooms[key];
            } else {
              rebuilt[key] = draft.rooms[key];
            }
          });
          draft.rooms = rebuilt;
          if (draft.npcs) {
            Object.keys(draft.npcs).forEach(function (nid) {
              var spec = draft.npcs[nid];
              if (spec && spec.room === alias) {
                spec.room = next;
              }
            });
          }
          if (draft.doors) {
            Object.keys(draft.doors).forEach(function (did) {
              var door = draft.doors[did];
              if (!door || typeof door !== "object") {
                return;
              }
              if (door.from === alias) {
                door.from = next;
              }
              if (door.to === alias) {
                door.to = next;
              }
            });
          }
        });
      });
      var nameInput = el("input", {
        type: "text",
        value: rooms[alias] === undefined || rooms[alias] === null ? "" : String(rooms[alias]),
        attrs: {
          "aria-label": "房间名 " + alias,
          "data-path": "rooms." + alias,
          "data-focus-key": "room-name:" + alias,
          "data-edit-label": "编辑房间名 rooms." + alias
        }
      });
      nameInput.addEventListener("input", function () {
        if (!canEdit()) {
          return;
        }
        var value = nameInput.value;
        applyEdit("编辑房间 rooms." + alias, function (draft) {
          if (draft.rooms && Object.prototype.hasOwnProperty.call(draft.rooms, alias)) {
            draft.rooms[alias] = value;
          }
        }, {coalesceKey: "room-name:" + alias});
      });
      var removeButton = el("button", {
        type: "button",
        className: "small-button danger-button",
        text: "移除",
        attrs: {"aria-label": "移除房间 " + alias}
      });
      removeButton.addEventListener("click", function () {
        if (!canEdit()) {
          return;
        }
        applyEdit("移除房间 " + alias, function (draft) {
          if (draft.rooms) {
            delete draft.rooms[alias];
          }
        });
        setStatus("已移除房间别名 " + alias + "；引用该别名的 NPC/门可能需修正。", "warn");
      });
      row.appendChild(fieldWrap("别名", aliasInput));
      row.appendChild(fieldWrap("房间名", nameInput));
      row.appendChild(el("div", {className: "editor-card-actions"}, [removeButton]));
      host.appendChild(row);
    });
    if (!aliases.length) {
      host.appendChild(el("p", {className: "hint", text: "尚未声明房间别名。"}));
    }
  }

  function roomSelectOptions(select, rooms, current) {
    rooms.forEach(function (alias) {
      select.appendChild(el("option", {value: alias, text: alias}));
    });
    if (current && rooms.indexOf(current) < 0) {
      select.appendChild(el("option", {value: current, text: current + "（未知别名）"}));
    }
  }

  function renderNpcsEditor() {
    var host = byId("npcsEditor");
    if (!host) {
      return;
    }
    clear(host);
    var npcs = (state.model && state.model.npcs) || {};
    var rooms = Object.keys((state.model && state.model.rooms) || {});
    var ids = Object.keys(npcs);
    ids.forEach(function (nid) {
      var spec = npcs[nid] && typeof npcs[nid] === "object" ? npcs[nid] : {};
      var card = el("div", {className: "editor-card"});
      var header = el("div", {className: "editor-card-header"});
      header.appendChild(el("div", {className: "editor-card-title", text: "NPC: " + nid}));
      var actions = el("div", {className: "editor-card-actions"});
      var copyButton = el("button", {
        type: "button",
        className: "small-button secondary",
        text: "复制",
        attrs: {"aria-label": "复制 NPC " + nid}
      });
      copyButton.addEventListener("click", function () {
        copyNpc(nid);
      });
      var deleteButton = el("button", {
        type: "button",
        className: "small-button danger-button",
        text: "删除",
        attrs: {"aria-label": "删除 NPC " + nid}
      });
      deleteButton.addEventListener("click", function () {
        deleteNpc(nid);
      });
      actions.appendChild(copyButton);
      actions.appendChild(deleteButton);
      header.appendChild(actions);
      card.appendChild(header);
      var grid = el("div", {className: "field-grid"});

      var roomSelect = el("select", {
        attrs: {
          "id": domId("npc-" + nid + "-room"),
          "data-path": "npcs." + nid + ".room",
          "data-focus-key": "npc:" + nid + ":room",
          "data-edit-label": "修改 NPC " + nid + " 的 room",
          "aria-label": "NPC " + nid + " room"
        }
      });
      if (!rooms.length) {
        roomSelect.appendChild(el("option", {value: "", text: "（暂无房间别名）"}));
      } else {
        roomSelectOptions(roomSelect, rooms, spec.room);
      }
      roomSelect.value = spec.room !== undefined && spec.room !== null ? String(spec.room) : "";
      roomSelect.addEventListener("change", function () {
        if (!canEdit()) {
          roomSelect.value = spec.room || "";
          return;
        }
        applyValueEdit("npcs." + nid + ".room", roomSelect.value, "修改 NPC " + nid + " 的 room", "npc-room:" + nid);
      });
      grid.appendChild(fieldWrap("room（房间别名）", roomSelect));

      function textField(field, labelText, multiline, optional) {
        var path = "npcs." + nid + "." + field;
        var attrs = {
          "data-path": path,
          "data-focus-key": "npc:" + nid + ":" + field,
          "data-edit-label": "编辑 NPC " + nid + " 的 " + field,
          "aria-label": "NPC " + nid + " " + field
        };
        if (multiline) {
          attrs.rows = field === "prompt" ? "3" : "2";
          attrs.spellcheck = "false";
        }
        var control = multiline
          ? el("textarea", {value: spec[field] === undefined || spec[field] === null ? "" : String(spec[field]), attrs: attrs})
          : el("input", {type: "text", value: spec[field] === undefined || spec[field] === null ? "" : String(spec[field]), attrs: attrs});
        control.addEventListener("input", function () {
          if (!canEdit()) {
            return;
          }
          var value = control.value;
          if (optional && value === "") {
            applyValueEdit(path, undefined, "编辑 NPC " + nid + " 的 " + field, "npc:" + nid + ":" + field, control);
          } else {
            applyValueEdit(path, value, "编辑 NPC " + nid + " 的 " + field, "npc:" + nid + ":" + field, control);
          }
        });
        return fieldWrap(labelText, control);
      }

      grid.appendChild(fieldWrap("object", (function () {
        var control = el("input", {
          type: "text",
          value: spec.object === undefined || spec.object === null ? "" : String(spec.object),
          placeholder: "obj_npc_marker",
          attrs: {
            "data-path": "npcs." + nid + ".object",
            "data-focus-key": "npc:" + nid + ":object",
            "data-edit-label": "编辑 NPC " + nid + " 的 object",
            "aria-label": "NPC " + nid + " object"
          }
        });
        control.addEventListener("input", function () {
          if (!canEdit()) {
            return;
          }
          applyValueEdit("npcs." + nid + ".object", control.value, "编辑 NPC " + nid + " 的 object", "npc:" + nid + ":object", control);
        });
        return control;
      })()));

      ["x", "y", "range"].forEach(function (field) {
        var control = el("input", {
          type: "number",
          step: "1",
          value: spec[field] === undefined || spec[field] === null ? "" : String(spec[field]),
          attrs: {
            "data-path": "npcs." + nid + "." + field,
            "data-focus-key": "npc:" + nid + ":" + field,
            "data-edit-label": "编辑 NPC " + nid + " 的 " + field,
            "aria-label": "NPC " + nid + " " + field
          }
        });
        if (field === "range") {
          control.setAttribute("min", "1");
        }
        bindNumberControl(control, "npcs." + nid + "." + field, "编辑 NPC " + nid + " 的 " + field, "npc:" + nid + ":" + field);
        grid.appendChild(fieldWrap(field, control));
      });

      grid.appendChild(textField("prompt", "prompt（对白）", true, false));
      grid.appendChild(textField("yes_text", "yes_text（YES 分支）", true, true));
      grid.appendChild(textField("no_text", "no_text（NO 分支）", true, true));

      var once = el("input", {
        type: "checkbox",
        id: domId("npc-" + nid + "-once"),
        checked: spec.once === undefined ? true : !!spec.once,
        attrs: {
          "data-path": "npcs." + nid + ".once",
          "data-focus-key": "npc:" + nid + ":once",
          "data-edit-label": "切换 NPC " + nid + " 的 once",
          "aria-label": "NPC " + nid + " once"
        }
      });
      once.addEventListener("change", function () {
        if (!canEdit()) {
          once.checked = !once.checked;
          return;
        }
        applyValueEdit("npcs." + nid + ".once", once.checked, "切换 NPC " + nid + " 的 once", "npc:" + nid + ":once", once);
      });
      grid.appendChild(checkboxWrap("once（触发后自毁）", once));
      card.appendChild(grid);
      host.appendChild(card);
    });
    if (!ids.length) {
      host.appendChild(el("p", {className: "hint", text: "尚未声明 NPC。"}));
    }
  }

  function renderDoorsEditor() {
    var host = byId("doorsEditor");
    if (!host) {
      return;
    }
    clear(host);
    var doors = (state.model && state.model.doors) || {};
    var rooms = Object.keys((state.model && state.model.rooms) || {});
    var ids = Object.keys(doors);
    ids.forEach(function (did) {
      var spec = doors[did] && typeof doors[did] === "object" ? doors[did] : {};
      var card = el("div", {className: "editor-card"});
      var header = el("div", {className: "editor-card-header"});
      header.appendChild(el("div", {className: "editor-card-title", text: "门: " + did}));
      var actions = el("div", {className: "editor-card-actions"});
      var deleteButton = el("button", {
        type: "button",
        className: "small-button danger-button",
        text: "删除",
        attrs: {"aria-label": "删除门 " + did}
      });
      deleteButton.addEventListener("click", function () {
        deleteDoor(did);
      });
      actions.appendChild(deleteButton);
      header.appendChild(actions);
      card.appendChild(header);
      var grid = el("div", {className: "field-grid"});
      ["from", "to"].forEach(function (field) {
        var select = el("select", {
          attrs: {
            "data-path": "doors." + did + "." + field,
            "data-focus-key": "door:" + did + ":" + field,
            "data-edit-label": "修改门 " + did + " 的 " + field,
            "aria-label": "门 " + did + " " + field
          }
        });
        if (!rooms.length) {
          select.appendChild(el("option", {value: "", text: "（暂无房间别名）"}));
        } else {
          roomSelectOptions(select, rooms, spec[field]);
        }
        select.value = spec[field] !== undefined && spec[field] !== null ? String(spec[field]) : "";
        select.addEventListener("change", function () {
          if (!canEdit()) {
            select.value = spec[field] || "";
            return;
          }
          applyValueEdit("doors." + did + "." + field, select.value, "修改门 " + did + " 的 " + field, "door:" + did + ":" + field);
        });
        grid.appendChild(fieldWrap(field, select));
      });
      ["x", "y", "spawn_x", "spawn_y"].forEach(function (field) {
        var control = el("input", {
          type: "number",
          step: "1",
          value: spec[field] === undefined || spec[field] === null ? "" : String(spec[field]),
          attrs: {
            "data-path": "doors." + did + "." + field,
            "data-focus-key": "door:" + did + ":" + field,
            "data-edit-label": "编辑门 " + did + " 的 " + field,
            "aria-label": "门 " + did + " " + field
          }
        });
        bindNumberControl(control, "doors." + did + "." + field, "编辑门 " + did + " 的 " + field, "door:" + did + ":" + field);
        grid.appendChild(fieldWrap(field, control));
      });
      card.appendChild(grid);
      host.appendChild(card);
    });
    if (!ids.length) {
      host.appendChild(el("p", {className: "hint", text: "尚未声明门。"}));
    }
  }
  /* ------------------------------------------------------------------ *
   * 命令式编辑历史（applyEdit / undo / redo）
   * ------------------------------------------------------------------ */

  function applyEdit(label, mutate, options) {
    if (!canEdit() || typeof mutate !== "function") {
      return false;
    }
    options = options || {};
    var before = M.clone(state.model);
    var draft = M.clone(state.model);
    mutate(draft);
    var after = draft;
    var now = Date.now();
    if (options.coalesceKey && state.undoStack.length) {
      var top = state.undoStack[state.undoStack.length - 1];
      if (top.coalesceKey === options.coalesceKey && (now - top.time) < 900) {
        top.after = M.clone(after);
        top.label = label;
        top.time = now;
        state.model = after;
        state.redoStack = [];
        afterModelChanged();
        return true;
      }
    }
    state.model = after;
    state.undoStack.push({
      label: label,
      before: before,
      after: M.clone(after),
      coalesceKey: options.coalesceKey || null,
      time: now
    });
    state.redoStack = [];
    afterModelChanged();
    return true;
  }

  function afterModelChanged() {
    state.latestExport = null;
    state.draftText = null;
    state.exportPending = true;
    state.exportSeq += 1;
    onAuthoringModelChanged();
    onVisualModelChanged();
    renderForm();
    renderResources();
    renderHistoryInfo();
    renderHistoryList();
    renderDraftDiff();
    renderExportPanel();
    renderSectionRooms();
    renderCliHandoff();
    updateDirty();
    scheduleExportPreview(false);
  }

  function undoEdit() {
    if (!state.undoStack.length) {
      return;
    }
    var cmd = state.undoStack.pop();
    state.redoStack.push(cmd);
    state.model = M.clone(cmd.before);
    afterModelChanged();
    setStatus("已撤销：" + cmd.label, "ok");
  }

  function redoEdit() {
    if (!state.redoStack.length) {
      return;
    }
    var cmd = state.redoStack.pop();
    state.undoStack.push(cmd);
    state.model = M.clone(cmd.after);
    afterModelChanged();
    setStatus("已重做：" + cmd.label, "ok");
  }

  function renderHistoryInfo() {
    var undoButton = byId("undoButton");
    var redoButton = byId("redoButton");
    var info = byId("historyInfo");
    if (undoButton) {
      undoButton.disabled = !state.undoStack.length;
    }
    if (redoButton) {
      redoButton.disabled = !state.redoStack.length;
    }
    if (info) {
      info.textContent = "可撤销 " + state.undoStack.length + " 步 · 可重做 " +
        state.redoStack.length + " 步";
    }
  }

  function renderHistoryList() {
    var host = byId("editHistoryList");
    if (!host) {
      return;
    }
    clear(host);
    if (!state.undoStack.length && !state.redoStack.length) {
      host.appendChild(el("li", {className: "hint", text: "尚无编辑历史（应用更改后会记录命令式步骤）。"}));
      return;
    }
    state.undoStack.forEach(function (cmd, index) {
      host.appendChild(el("li", {text: (index + 1) + ". " + cmd.label}));
    });
    state.redoStack.slice().reverse().forEach(function (cmd) {
      host.appendChild(el("li", {className: "hint", text: "（已撤销，可重做）" + cmd.label}));
    });
  }

  function updateDirty() {
    var indicator = byId("unsavedIndicator");
    if (!indicator) {
      updateSaveButton();
      return;
    }
    if (!state.model) {
      indicator.textContent = "";
      indicator.className = "unsaved-indicator";
      updateSaveButton();
      return;
    }
    if (!isDiskBound()) {
      if (state.project && state.project.mode === "demo") {
        indicator.textContent = "离线演示（未绑定磁盘文件）";
      } else {
        indicator.textContent = "● 未绑定磁盘草稿（写回前请先从工程文件列表打开目标）";
      }
      indicator.className = "unsaved-indicator dirty";
      updateSaveButton();
      return;
    }
    var dirty = true;
    if (state.cleanModelJson !== null && state.cleanModelJson !== undefined) {
      try {
        dirty = JSON.stringify(state.model) !== state.cleanModelJson;
      } catch (err) {
        dirty = true;
      }
    }
    if (dirty) {
      indicator.textContent = "● 有未保存的草稿更改";
      indicator.className = "unsaved-indicator dirty";
    } else {
      indicator.textContent = "已同步（无未保存更改）";
      indicator.className = "unsaved-indicator clean";
    }
    updateSaveButton();
  }

  function updateSaveButton() {
    var button = byId("saveButton");
    if (!button) {
      return;
    }
    var writable = !!(state.project && state.project.writable);
    var reason = saveDisabledReason();
    button.hidden = !writable;
    button.disabled = !!reason;
    if (writable && reason) {
      button.title = reason;
      button.setAttribute("aria-label", "写回文件不可用：" + reason);
    } else {
      button.removeAttribute("title");
      button.removeAttribute("aria-label");
    }
  }

  /* ------------------------------------------------------------------ *
   * 结构增删（房间/NPC/门/order）
   * ------------------------------------------------------------------ */

  function addRoom() {
    if (!canEdit()) {
      return;
    }
    var rooms = state.model.rooms && typeof state.model.rooms === "object"
      ? state.model.rooms : {};
    var alias = uniqueKey("room", rooms);
    var roomName = defaultRoomName();
    applyEdit("添加房间 " + alias, function (draft) {
      if (!draft.rooms || typeof draft.rooms !== "object" || Array.isArray(draft.rooms)) {
        draft.rooms = {};
      }
      draft.rooms[alias] = roomName;
    });
    setStatus("已添加房间别名 " + alias + "。", "ok");
  }

  function defaultPrompt(cjk) {
    return cjk ? "* 新角色对话。/%%" : "* New character dialogue./%%";
  }

  function addNpc() {
    if (!canEdit()) {
      return;
    }
    var npcs = state.model.npcs && typeof state.model.npcs === "object"
      ? state.model.npcs : {};
    var id = uniqueKey("npc", npcs);
    var rooms = Object.keys(state.model.rooms || {});
    var room = rooms.length ? rooms[0] : "";
    var objectName = defaultObjectName();
    var prompt = defaultPrompt(!!state.model.cjk);
    applyEdit("添加 NPC " + id, function (draft) {
      if (!draft.npcs || typeof draft.npcs !== "object" || Array.isArray(draft.npcs)) {
        draft.npcs = {};
      }
      draft.npcs[id] = {
        room: room,
        object: objectName,
        x: 160,
        y: 160,
        range: 60,
        prompt: prompt,
        once: true
      };
      if (!Array.isArray(draft.order)) {
        draft.order = [];
      }
      draft.order.push("npc:" + id);
    });
    setStatus("已添加 NPC " + id + " 并排入 order 末尾。", "ok");
  }

  function copyNpc(originalId) {
    if (!canEdit()) {
      return;
    }
    var npcs = state.model.npcs || {};
    if (!npcs[originalId]) {
      return;
    }
    var newId = nextCopyId(originalId, npcs);
    var spec = M.clone(npcs[originalId]);
    applyEdit("复制 NPC " + originalId + " → " + newId, function (draft) {
      if (!draft.npcs || !draft.npcs[originalId]) {
        return;
      }
      draft.npcs[newId] = M.clone(draft.npcs[originalId]);
      if (!Array.isArray(draft.order)) {
        draft.order = [];
      }
      var ref = "npc:" + originalId;
      var index = draft.order.indexOf(ref);
      if (index >= 0) {
        draft.order.splice(index + 1, 0, "npc:" + newId);
      } else {
        draft.order.push("npc:" + newId);
      }
    });
    setStatus("已复制 NPC 为 " + newId + "。", "ok");
  }

  function deleteNpc(nid) {
    if (!canEdit()) {
      return;
    }
    var removedStates = 0;
    applyEdit("删除 NPC " + nid, function (draft) {
      if (draft.npcs) {
        delete draft.npcs[nid];
      }
      if (Array.isArray(draft.order)) {
        draft.order = draft.order.filter(function (ref) {
          return ref !== "npc:" + nid;
        });
      }
      if (draft.states && typeof draft.states === "object" && !Array.isArray(draft.states)) {
        Object.keys(draft.states).forEach(function (sid) {
          if (sid === "persistence" || sid === "initial") {
            return;
          }
          var spec = draft.states[sid];
          if (spec && typeof spec === "object" && spec.enter &&
              spec.enter.npc === nid) {
            delete draft.states[sid];
            removedStates += 1;
          }
        });
      }
    });
    setStatus(removedStates
      ? "已删除 NPC " + nid + "，并清理 " + removedStates + " 个依赖它的状态声明。"
      : "已删除 NPC " + nid + "（order 引用已同步移除）。", "ok");
  }

  function addDoor() {
    if (!canEdit()) {
      return;
    }
    var doors = state.model.doors && typeof state.model.doors === "object"
      ? state.model.doors : {};
    var id = uniqueKey("door", doors);
    var aliases = Object.keys(state.model.rooms || {});
    var from = aliases.length ? aliases[0] : "";
    var to = aliases.length > 1 ? aliases[1] : from;
    applyEdit("添加门 " + id, function (draft) {
      if (!draft.doors || typeof draft.doors !== "object" || Array.isArray(draft.doors)) {
        draft.doors = {};
      }
      draft.doors[id] = {
        from: from,
        to: to,
        x: 160,
        y: 120,
        spawn_x: 160,
        spawn_y: 220
      };
      if (!Array.isArray(draft.order)) {
        draft.order = [];
      }
      draft.order.push("door:" + id);
    });
    setStatus("已添加门 " + id + " 并排入 order 末尾。", "ok");
  }

  function deleteDoor(did) {
    if (!canEdit()) {
      return;
    }
    applyEdit("删除门 " + did, function (draft) {
      if (draft.doors) {
        delete draft.doors[did];
      }
      if (Array.isArray(draft.order)) {
        draft.order = draft.order.filter(function (ref) {
          return ref !== "door:" + did;
        });
      }
    });
    setStatus("已删除门 " + did + "（order 引用已同步移除）。", "ok");
  }

  function addOrderRef(ref) {
    if (!canEdit() || !ref) {
      return;
    }
    if (Array.isArray(state.model.order) && state.model.order.indexOf(ref) >= 0) {
      setStatus("order 已包含引用 " + ref + "。", "warn");
      return;
    }
    applyEdit("添加 order 引用 " + ref, function (draft) {
      if (!Array.isArray(draft.order)) {
        draft.order = [];
      }
      draft.order.push(ref);
    });
  }

  function removeOrderRef(index) {
    if (!canEdit()) {
      return;
    }
    var ref = Array.isArray(state.model.order) ? state.model.order[index] : null;
    if (ref === null || ref === undefined) {
      return;
    }
    applyEdit("移除 order 引用 " + ref, function (draft) {
      if (Array.isArray(draft.order)) {
        draft.order.splice(index, 1);
      }
    });
  }

  function moveOrderRef(index, delta) {
    if (!canEdit()) {
      return;
    }
    var order = Array.isArray(state.model.order) ? state.model.order : [];
    var target = index + delta;
    if (index < 0 || index >= order.length || target < 0 || target >= order.length) {
      return;
    }
    var ref = order[index];
    applyEdit((delta < 0 ? "上移 order " : "下移 order ") + ref, function (draft) {
      if (!Array.isArray(draft.order)) {
        return;
      }
      var swapped = draft.order[index];
      draft.order[index] = draft.order[target];
      draft.order[target] = swapped;
    });
  }

  function renderOrderEditor() {
    var host = byId("orderEditor");
    if (!host) {
      return;
    }
    clear(host);
    var order = state.model && Array.isArray(state.model.order) ? state.model.order : [];
    order.forEach(function (ref, index) {
      var li = el("li");
      li.appendChild(el("span", {className: "order-ref", text: String(ref)}));
      var upButton = el("button", {
        type: "button",
        className: "small-button secondary",
        text: "上移",
        disabled: index === 0,
        attrs: {"aria-label": "上移 " + ref}
      });
      upButton.addEventListener("click", function () {
        moveOrderRef(index, -1);
      });
      var downButton = el("button", {
        type: "button",
        className: "small-button secondary",
        text: "下移",
        disabled: index === order.length - 1,
        attrs: {"aria-label": "下移 " + ref}
      });
      downButton.addEventListener("click", function () {
        moveOrderRef(index, 1);
      });
      var removeButton = el("button", {
        type: "button",
        className: "small-button danger-button",
        text: "移除",
        attrs: {"aria-label": "移除 order 引用 " + ref}
      });
      removeButton.addEventListener("click", function () {
        removeOrderRef(index);
      });
      li.appendChild(upButton);
      li.appendChild(downButton);
      li.appendChild(removeButton);
      host.appendChild(li);
    });
    if (!order.length) {
      host.appendChild(el("li", {className: "hint", text: "order 为空（合同要求非空，且每个 npc/door 恰好排入一次）。"}));
    }
    var select = byId("orderAddSelect");
    if (!select) {
      return;
    }
    clear(select);
    var existing = {};
    order.forEach(function (ref) {
      existing[String(ref)] = true;
    });
    var candidates = [];
    Object.keys((state.model && state.model.npcs) || {}).forEach(function (nid) {
      var ref = "npc:" + nid;
      if (!existing[ref]) {
        candidates.push(ref);
      }
    });
    Object.keys((state.model && state.model.doors) || {}).forEach(function (did) {
      var ref = "door:" + did;
      if (!existing[ref]) {
        candidates.push(ref);
      }
    });
    if (candidates.length) {
      candidates.forEach(function (ref) {
        select.appendChild(el("option", {value: ref, text: ref}));
      });
      select.disabled = !canEdit();
    } else {
      select.appendChild(el("option", {value: "", text: "（暂无未加入的引用）", disabled: true}));
      select.disabled = true;
    }
    var addButton = byId("addOrderButton");
    if (addButton) {
      addButton.disabled = !canEdit() || !candidates.length;
    }
  }

  /* ------------------------------------------------------------------ *
   * 状态机编辑
   * ------------------------------------------------------------------ */

  function stateIds(states) {
    return Object.keys(states || {}).filter(function (key) {
      return key !== "persistence" && key !== "initial";
    });
  }

  function ensureStateObject(draft, sid) {
    if (!draft.states || typeof draft.states !== "object" || Array.isArray(draft.states)) {
      draft.states = {};
    }
    var spec = draft.states[sid];
    if (spec === null || spec === undefined || typeof spec !== "object" || Array.isArray(spec)) {
      spec = {};
      draft.states[sid] = spec;
    }
    return spec;
  }

  function renderStatesEditor() {
    var empty = byId("statesEmpty");
    var editor = byId("statesEditor");
    var list = byId("statesList");
    var states = state.model && state.model.states;
    if (!states || typeof states !== "object" || Array.isArray(states)) {
      if (empty) {
        empty.hidden = false;
      }
      if (editor) {
        editor.hidden = true;
      }
      if (list) {
        clear(list);
      }
      return;
    }
    if (empty) {
      empty.hidden = true;
    }
    if (editor) {
      editor.hidden = false;
    }
    var persistence = byId("statesPersistence");
    if (persistence) {
      persistence.value = states.persistence || "session";
      persistence.disabled = !canEdit();
    }
    var initial = byId("statesInitial");
    var ids = stateIds(states);
    if (initial) {
      clear(initial);
      ids.forEach(function (sid) {
        initial.appendChild(el("option", {value: sid, text: sid}));
      });
      if (states.initial && ids.indexOf(states.initial) < 0) {
        initial.appendChild(el("option", {value: states.initial, text: states.initial + "（未知状态）"}));
      }
      initial.value = states.initial || (ids.length ? ids[0] : "");
      initial.disabled = !canEdit() || !ids.length;
    }
    if (!list) {
      return;
    }
    clear(list);
    if (!ids.length) {
      list.appendChild(el("p", {className: "hint", text: "尚未声明状态 id；至少需要一个状态（initial 可以是裸键空规格）。"}));
      return;
    }
    var npcIds = Object.keys((state.model && state.model.npcs) || {});
    ids.forEach(function (sid) {
      var spec = states[sid];
      if (spec === null || spec === undefined || typeof spec !== "object" || Array.isArray(spec)) {
        spec = {};
      }
      var isInitial = sid === states.initial;
      var card = el("div", {className: "editor-card"});
      var header = el("div", {className: "editor-card-header"});
      header.appendChild(el("div", {
        className: "editor-card-title",
        text: "状态: " + sid + (isInitial ? "（initial）" : "")
      }));
      var actions = el("div", {className: "editor-card-actions"});
      var deleteButton = el("button", {
        type: "button",
        className: "small-button danger-button",
        text: "删除",
        attrs: {"aria-label": "删除状态 " + sid}
      });
      deleteButton.addEventListener("click", function () {
        deleteState(sid);
      });
      actions.appendChild(deleteButton);
      header.appendChild(actions);
      card.appendChild(header);
      var grid = el("div", {className: "field-grid"});
      if (isInitial) {
        grid.appendChild(el("p", {
          className: "hint",
          text: "初始态是入口，只允许声明 code（enter / require 不合法）。"
        }));
      } else {
        var enterNpc = el("select", {
          attrs: {
            "id": domId("state-" + sid + "-enter-npc"),
            "data-path": "states." + sid + ".enter.npc",
            "data-focus-key": "state:" + sid + ":enter-npc",
            "data-edit-label": "修改状态 " + sid + " 的 enter.npc",
            "aria-label": "状态 " + sid + " enter.npc"
          }
        });
        enterNpc.appendChild(el("option", {value: "", text: "（无 enter）"}));
        npcIds.forEach(function (nid) {
          enterNpc.appendChild(el("option", {value: nid, text: nid}));
        });
        var currentNpc = spec.enter && spec.enter.npc !== undefined && spec.enter.npc !== null
          ? String(spec.enter.npc) : "";
        if (currentNpc && npcIds.indexOf(currentNpc) < 0) {
          enterNpc.appendChild(el("option", {value: currentNpc, text: currentNpc + "（未知 NPC）"}));
        }
        enterNpc.value = currentNpc;
        enterNpc.addEventListener("change", function () {
          if (!canEdit()) {
            enterNpc.value = currentNpc;
            return;
          }
          var value = enterNpc.value;
          applyEdit("修改状态 " + sid + " 的 enter.npc", function (draft) {
            var target = ensureStateObject(draft, sid);
            if (!value) {
              delete target.enter;
              return;
            }
            if (!target.enter || typeof target.enter !== "object" || Array.isArray(target.enter)) {
              target.enter = {};
            }
            target.enter.npc = value;
          });
        });
        grid.appendChild(fieldWrap("enter.npc", enterNpc));

        var enterAnswer = el("select", {
          attrs: {
            "id": domId("state-" + sid + "-enter-answer"),
            "data-path": "states." + sid + ".enter.answer",
            "data-focus-key": "state:" + sid + ":enter-answer",
            "data-edit-label": "修改状态 " + sid + " 的 enter.answer",
            "aria-label": "状态 " + sid + " enter.answer"
          }
        });
        enterAnswer.appendChild(el("option", {value: "", text: "（无 answer · 纯对话 NPC）"}));
        enterAnswer.appendChild(el("option", {value: "yes", text: "yes"}));
        enterAnswer.appendChild(el("option", {value: "no", text: "no"}));
        var currentAnswer = spec.enter && spec.enter.answer !== undefined && spec.enter.answer !== null
          ? String(spec.enter.answer) : "";
        if (currentAnswer && ["yes", "no", ""].indexOf(currentAnswer) < 0) {
          enterAnswer.appendChild(el("option", {value: currentAnswer, text: currentAnswer + "（未知）"}));
        }
        enterAnswer.value = currentAnswer;
        enterAnswer.addEventListener("change", function () {
          if (!canEdit()) {
            enterAnswer.value = currentAnswer;
            return;
          }
          var value = enterAnswer.value;
          applyEdit("修改状态 " + sid + " 的 enter.answer", function (draft) {
            var target = ensureStateObject(draft, sid);
            if (!target.enter || typeof target.enter !== "object" || Array.isArray(target.enter)) {
              if (!value) {
                return;
              }
              target.enter = {};
            }
            if (value) {
              target.enter.answer = value;
            } else {
              delete target.enter.answer;
            }
            if (!target.enter.npc && !target.enter.answer) {
              delete target.enter;
            }
          });
        });
        grid.appendChild(fieldWrap("enter.answer", enterAnswer));

        var requireSelect = el("select", {
          attrs: {
            "id": domId("state-" + sid + "-require"),
            "data-path": "states." + sid + ".require",
            "data-focus-key": "state:" + sid + ":require",
            "data-edit-label": "修改状态 " + sid + " 的 require",
            "aria-label": "状态 " + sid + " require"
          }
        });
        requireSelect.appendChild(el("option", {value: "", text: "（无 require）"}));
        ids.forEach(function (candidate) {
          if (candidate !== sid) {
            requireSelect.appendChild(el("option", {value: candidate, text: candidate}));
          }
        });
        var currentRequire = spec.require !== undefined && spec.require !== null
          ? String(spec.require) : "";
        if (currentRequire && ids.indexOf(currentRequire) < 0) {
          requireSelect.appendChild(el("option", {value: currentRequire, text: currentRequire + "（未声明）"}));
        }
        requireSelect.value = currentRequire;
        requireSelect.addEventListener("change", function () {
          if (!canEdit()) {
            requireSelect.value = currentRequire;
            return;
          }
          var value = requireSelect.value;
          applyEdit("修改状态 " + sid + " 的 require", function (draft) {
            var target = ensureStateObject(draft, sid);
            if (value) {
              target.require = value;
            } else {
              delete target.require;
            }
          });
        });
        grid.appendChild(fieldWrap("require", requireSelect));
      }

      var codeControl = el("input", {
        type: "number",
        step: "1",
        min: "0",
        max: "999",
        value: spec.code === undefined || spec.code === null ? "" : String(spec.code),
        attrs: {
          "id": domId("state-" + sid + "-code"),
          "data-path": "states." + sid + ".code",
          "data-focus-key": "state:" + sid + ":code",
          "data-edit-label": "修改状态 " + sid + " 的 code",
          "aria-label": "状态 " + sid + " code"
        }
      });
      bindNumberControl(codeControl, "states." + sid + ".code", "修改状态 " + sid + " 的 code", "state:" + sid + ":code");
      grid.appendChild(fieldWrap("code（旗标编码 0-999，可选）", codeControl, "code 需要顶层声明 flag_id；persistence=flag 时每个状态都必须有 code。"));
      card.appendChild(grid);
      list.appendChild(card);
    });
  }

  function addStatesMachine() {
    if (!canEdit()) {
      return;
    }
    applyEdit("添加状态机", function (draft) {
      draft.states = {persistence: "session", initial: "idle", idle: null};
    });
    setStatus("已添加空状态机（initial=idle 裸键空规格）；可继续添加状态。", "ok");
  }

  function removeStatesMachine() {
    if (!canEdit()) {
      return;
    }
    applyEdit("移除状态机", function (draft) {
      delete draft.states;
    });
    setStatus("已移除状态机 states 块。", "warn");
  }

  function addState() {
    if (!canEdit()) {
      return;
    }
    var states = state.model && state.model.states;
    if (!states || typeof states !== "object" || Array.isArray(states)) {
      addStatesMachine();
      return;
    }
    var id = uniqueKey("state", states);
    var npcIds = Object.keys(state.model.npcs || {});
    var firstNpc = npcIds.length ? npcIds[0] : null;
    var firstPrompt = firstNpc && state.model.npcs[firstNpc]
      ? String(state.model.npcs[firstNpc].prompt || "")
      : "";
    var initial = states.initial;
    applyEdit("添加状态 " + id, function (draft) {
      if (!draft.states || typeof draft.states !== "object" || Array.isArray(draft.states)) {
        return;
      }
      var spec = {};
      if (firstNpc && draft.npcs && draft.npcs[firstNpc]) {
        var enter = {npc: firstNpc};
        if (firstPrompt.indexOf("\\C") >= 0) {
          enter.answer = "yes";
        }
        spec.enter = enter;
      }
      if (initial && initial !== id) {
        spec.require = initial;
      }
      draft.states[id] = spec;
    });
    setStatus("已添加状态 " + id + "；请核对 enter/answer/require 与触发歧义。", "ok");
  }

  function deleteState(sid) {
    if (!canEdit()) {
      return;
    }
    applyEdit("删除状态 " + sid, function (draft) {
      if (!draft.states || typeof draft.states !== "object") {
        return;
      }
      delete draft.states[sid];
      var remaining = stateIds(draft.states);
      if (!remaining.length) {
        delete draft.states;
        return;
      }
      if (draft.states.initial === sid) {
        draft.states.initial = remaining[0];
      }
    });
    setStatus("已删除状态 " + sid + "；如有其他状态 require 它，请继续修正。", "warn");
  }

  /* ------------------------------------------------------------------ *
   * 表单总渲染与草稿导出预览
   * ------------------------------------------------------------------ */

  function renderV1Fields() {
    var host = byId("v1Fields");
    if (!host) {
      return;
    }
    clear(host);
    var model = state.model;
    if (!model || model.schema !== V1_SCHEMA) {
      return;
    }
    var npc = model.npc && typeof model.npc === "object" ? model.npc : {};
    function row(label, path, value, multiline) {
      var attrs = {
        "data-path": path,
        "data-focus-key": "v1:" + path,
        "aria-label": label
      };
      var control = multiline
        ? el("textarea", {
          readOnly: true,
          rows: "2",
          value: value === null || value === undefined ? "" : String(value),
          attrs: attrs
        })
        : el("input", {
          type: "text",
          readOnly: true,
          value: value === null || value === undefined ? "" : String(value),
          attrs: attrs
        });
      host.appendChild(fieldWrap(label, control));
    }
    row("schema", "schema", model.schema);
    row("patch_id", "patch_id", model.patch_id);
    row("room", "room", model.room);
    row("flag_id", "flag_id", model.flag_id);
    row("cjk", "cjk", model.cjk ? "true" : "false");
    row("npc.object", "npc.object", npc.object);
    row("npc.x", "npc.x", npc.x);
    row("npc.y", "npc.y", npc.y);
    row("npc.range", "npc.range", npc.range);
    row("npc.prompt", "npc.prompt", npc.prompt, true);
    row("npc.yes_text", "npc.yes_text", npc.yes_text, true);
    row("npc.no_text", "npc.no_text", npc.no_text, true);
    row("npc.yes_goto", "npc.yes_goto", npc.yes_goto);
    row("npc.yes_item", "npc.yes_item", npc.yes_item);
    row("npc.once", "npc.once", npc.once === undefined ? "true" : String(!!npc.once));
  }

  function syncTopFields() {
    var model = state.model;
    var patch = byId("fieldPatchId");
    var flag = byId("fieldFlagId");
    var cjk = byId("fieldCjk");
    var schema = byId("schemaValue");
    if (patch) {
      patch.value = model && model.patch_id !== undefined && model.patch_id !== null
        ? String(model.patch_id) : "";
      patch.disabled = !canEdit();
    }
    if (flag) {
      flag.value = model && model.flag_id !== undefined && model.flag_id !== null
        ? String(model.flag_id) : "";
      flag.disabled = !canEdit();
    }
    if (cjk) {
      cjk.checked = !!(model && model.cjk);
      cjk.disabled = !canEdit();
    }
    if (schema) {
      schema.textContent = model ? (model.schema || "（未知）") : "（未载入）";
    }
  }

  function renderForm() {
    var saved = captureFocus();
    var model = state.model;
    var v1Form = byId("v1Form");
    var v2Form = byId("v2Form");
    var notice = byId("readOnlyNotice");
    if (!model) {
      if (v1Form) {
        v1Form.hidden = true;
      }
      if (v2Form) {
        v2Form.hidden = true;
      }
      if (notice) {
        notice.hidden = false;
        notice.textContent = "尚未载入模型：请打开 YAML 文件或载入演示示例。";
      }
      syncTopFields();
      renderV1Fields();
      restoreFocus(saved);
      return;
    }
    var isV1 = model.schema === V1_SCHEMA;
    var isV2 = model.schema === V2_SCHEMA;
    if (v1Form) {
      v1Form.hidden = !isV1;
    }
    if (v2Form) {
      v2Form.hidden = !isV2;
    }
    if (notice) {
      if (isV1) {
        notice.hidden = false;
        notice.textContent = "当前模型为只读（v1 定义）；表单已禁用，可在「工程」页查看 v1→v2 迁移预览。";
      } else if (!isV2) {
        notice.hidden = false;
        notice.textContent = "当前模型 schema 不受支持，表单只读；请重新打开 v1/v2 定义。";
      } else {
        notice.hidden = true;
      }
    }
    syncTopFields();
    if (isV1) {
      renderV1Fields();
    } else if (isV2) {
      renderV1Fields();
      renderRoomsEditor();
      renderNpcsEditor();
      renderDoorsEditor();
      renderOrderEditor();
      renderStatesEditor();
    }
    restoreFocus(saved);
  }

  function scheduleExportPreview(immediate) {
    state.exportSeq += 1;
    var seq = state.exportSeq;
    if (state.exportTimer) {
      clearTimeout(state.exportTimer);
      state.exportTimer = null;
    }
    if (!state.model) {
      state.latestExport = null;
      state.draftText = null;
      state.exportPending = false;
      renderExportPanel();
      renderDraftDiff();
      return;
    }
    state.exportPending = true;
    renderExportPanel();
    renderDraftDiff();
    var run = function () {
      state.exportTimer = null;
      runExportPreview(seq);
    };
    if (immediate) {
      run();
    } else {
      state.exportTimer = setTimeout(run, 140);
    }
  }

  function runExportPreview(seq) {
    apiCall("POST", "/api/export", {model: state.model}).then(function (resp) {
      if (seq !== state.exportSeq) {
        return;
      }
      if (resp.status < 200 || resp.status >= 300 || !resp.data) {
        throw new Error(resp.data && resp.data.error
          ? resp.data.error : ("HTTP " + resp.status));
      }
      var data = resp.data;
      state.exportPending = false;
      state.latestExport = data;
      state.draftText = typeof data.text === "string" ? data.text : null;
      renderExportPanel();
      renderDraftDiff();
      updateDirty();
      if (!data.ok) {
        applyFieldErrors(data.errors || []);
      }
    }).catch(function (err) {
      if (seq !== state.exportSeq) {
        return;
      }
      state.exportPending = false;
      state.latestExport = null;
      state.draftText = null;
      renderExportPanel();
      renderDraftDiff();
      var validation = byId("exportValidation");
      if (validation) {
        validation.className = "validation-summary error";
        validation.textContent = "导出预览失败：" + (err && err.message ? err.message : String(err));
      }
    });
  }

  function renderExportPanel() {
    var preview = byId("exportPreview");
    var validation = byId("exportValidation");
    if (state.exportPending) {
      if (!state.latestExport && preview) {
        preview.textContent = "";
      }
      if (validation) {
        validation.className = "validation-summary";
        validation.textContent = "正在生成导出预览…";
      }
      return;
    }
    var data = state.latestExport;
    if (!data) {
      if (preview) {
        preview.textContent = "";
      }
      if (validation) {
        validation.className = "validation-summary";
        validation.textContent = state.model ? "尚未生成导出预览。" : "尚未载入模型。";
      }
      return;
    }
    if (preview) {
      preview.textContent = typeof data.text === "string" ? data.text : "";
    }
    if (!validation) {
      return;
    }
    if (data.ok) {
      validation.className = "validation-summary ok";
      validation.textContent = "导出校验通过 · " + (data.version || "?") +
        " · " + (data.schema || "—") + " · 阶段 " + (data.stage || "—");
    } else {
      validation.className = "validation-summary error";
      var messages = (data.errors || []).map(function (err) {
        return (err.code ? "[" + err.code + "] " : "") +
          (err.field ? err.field + "：" : "") + (err.message || "");
      });
      validation.textContent = "导出校验失败：" +
        (messages.length ? messages.join("；") : "未知错误");
    }
  }

  function renderDraftDiff() {
    var host = byId("draftDiff");
    if (!host) {
      return;
    }
    if (!state.model) {
      clear(host);
      host.appendChild(el("div", {className: "diff-empty", text: "尚未载入模型。"}));
      return;
    }
    if (state.exportPending && !state.latestExport) {
      clear(host);
      host.appendChild(el("div", {className: "diff-empty", text: "正在生成草稿导出预览…"}));
      return;
    }
    var draft = state.latestExport && typeof state.latestExport.text === "string"
      ? state.latestExport.text
      : (state.draftText || "");
    renderDiffInto(host, state.baselineText || "", draft);
  }

  /* ------------------------------------------------------------------ *
   * 资源选择
   * ------------------------------------------------------------------ */

  function resourceDisplayName(resource) {
    if (!resource || typeof resource !== "object") {
      return "?";
    }
    return String(resource.name || resource.id || "?");
  }

  function resourceType(resource) {
    return resource && resource.type ? String(resource.type) : "other";
  }

  function selectedResourceIds() {
    return Object.keys(state.resources.selected).filter(function (key) {
      return !!state.resources.selected[key];
    });
  }

  function findResourceById(id) {
    var catalog = state.resources.catalog || [];
    var wanted = String(id);
    for (var i = 0; i < catalog.length; i += 1) {
      if (catalog[i] && String(catalog[i].id) === wanted) {
        return catalog[i];
      }
    }
    return null;
  }

  function renderResourceDetail() {
    var host = byId("resourceDetailBody");
    if (!host) {
      return;
    }
    clear(host);
    var resource = state.resources.detailId
      ? findResourceById(state.resources.detailId) : null;
    if (!resource) {
      host.appendChild(el("p", {className: "hint", text: "点击资源名称查看身份与能力。"}));
      return;
    }
    var info = el("dl", {className: "project-info"});
    function pair(term, value) {
      info.appendChild(el("dt", {text: term}));
      info.appendChild(el("dd", {text: value || "—"}));
    }
    pair("名称", resource.name);
    pair("id", resource.id);
    pair("类型", resource.type);
    pair("能力", (Array.isArray(resource.capabilities) ? resource.capabilities : []).join("、"));
    pair("说明", resource.note);
    var match = state.resources.match || (M ? M.matchResources(state.resources.catalog, state.model) : null);
    if (match) {
      var used = (match.matchedRefs || []).indexOf(String(resource.id)) >= 0;
      pair("模型引用", used ? "是（当前模型已引用）" : "否（当前模型未引用）");
    }
    host.appendChild(info);
  }

  function renderResourceSelectionSummary() {
    var host = byId("resourceSelectionSummary");
    if (!host) {
      return;
    }
    clear(host);
    var ids = selectedResourceIds();
    if (!ids.length) {
      host.appendChild(el("p", {
        className: "hint",
        text: "尚未勾选资源。勾选状态会在筛选与翻页之间保留。"
      }));
      return;
    }
    var names = ids.map(function (id) {
      var resource = findResourceById(id);
      return resource ? resourceDisplayName(resource) : id;
    });
    host.appendChild(el("p", {
      text: "已勾选 " + ids.length + " 项：" + names.join("、")
    }));
  }

  function renderResourceMatch() {
    var host = byId("resourceMatch");
    if (!host) {
      return;
    }
    clear(host);
    if (!M) {
      host.appendChild(el("p", {className: "hint", text: "模型函数不可用。"}));
      return;
    }
    var match = M.matchResources(state.resources.catalog, state.model);
    state.resources.match = match;
    var grid = el("div", {className: "match-grid"});
    function box(title, items, missing) {
      var node = el("div", {className: "match-box" + (missing && items.length ? " missing" : "")});
      node.appendChild(el("h4", {text: title + "（" + items.length + "）"}));
      var list = el("ul");
      if (items.length) {
        items.forEach(function (item) {
          list.appendChild(el("li", {
            text: typeof item === "string" ? item : resourceDisplayName(item)
          }));
        });
      } else {
        list.appendChild(el("li", {className: "hint", text: "（无）"}));
      }
      node.appendChild(list);
      grid.appendChild(node);
    }
    box("已选引用（来自模型）", match.selected || [], false);
    box("已匹配资源", match.matched || [], false);
    box("缺失引用", match.missing || [], true);
    box("未匹配资源", match.unmatched || [], false);
    host.appendChild(grid);
  }

  function renderResources() {
    var listHost = byId("resourceList");
    if (!listHost) {
      return;
    }
    clear(listHost);
    var catalog = state.resources.catalog || [];
    var filtered = M
      ? M.filterResources(catalog, state.resources.query, state.resources.type)
      : catalog;
    var pageData = M
      ? M.paginate(filtered, state.resources.page, state.resources.pageSize)
      : {items: filtered, page: 1, pages: 1, hasPrev: false, hasNext: false, total: filtered.length, start: 0, end: filtered.length};
    state.resources.page = pageData.page;
    state.resources.pageData = pageData;
    pageData.items.forEach(function (resource) {
      var id = String(resource.id !== undefined ? resource.id : resource.name);
      var checked = !!state.resources.selected[id];
      var item = el("div", {className: "resource-item" + (checked ? " selected" : "")});
      var checkbox = el("input", {
        type: "checkbox",
        checked: checked,
        attrs: {"aria-label": "选择资源 " + resourceDisplayName(resource)}
      });
      checkbox.addEventListener("change", function () {
        if (checkbox.checked) {
          state.resources.selected[id] = true;
        } else {
          delete state.resources.selected[id];
        }
        renderResources();
      });
      item.appendChild(checkbox);
      var main = el("div", {className: "resource-main"});
      var titleRow = el("div");
      var nameButton = el("button", {
        type: "button",
        className: "resource-name",
        text: resourceDisplayName(resource),
        attrs: {"aria-label": "查看资源详情 " + resourceDisplayName(resource)}
      });
      nameButton.addEventListener("click", function () {
        state.resources.detailId = id;
        renderResourceDetail();
      });
      titleRow.appendChild(nameButton);
      titleRow.appendChild(document.createTextNode(" "));
      titleRow.appendChild(el("span", {className: "badge " + resourceType(resource), text: resourceType(resource)}));
      main.appendChild(titleRow);
      main.appendChild(el("p", {className: "field-hint", text: "id: " + id}));
      var capabilities = Array.isArray(resource.capabilities) ? resource.capabilities : [];
      if (capabilities.length) {
        main.appendChild(el("p", {className: "field-hint", text: "能力：" + capabilities.join("、")}));
      }
      if (resource.note) {
        main.appendChild(el("p", {className: "field-hint", text: resource.note}));
      }
      item.appendChild(main);
      listHost.appendChild(item);
    });
    if (!pageData.items.length) {
      listHost.appendChild(el("p", {className: "hint", text: "没有匹配当前搜索/筛选条件的资源。"}));
    }
    var pageInfo = byId("resourcePageInfo");
    if (pageInfo) {
      pageInfo.textContent = "第 " + pageData.page + " / " + pageData.pages +
        " 页（共 " + pageData.total + " 项）";
    }
    var prev = byId("resourcePrev");
    var next = byId("resourceNext");
    if (prev) {
      prev.disabled = !pageData.hasPrev;
    }
    if (next) {
      next.disabled = !pageData.hasNext;
    }
    renderResourceDetail();
    renderResourceSelectionSummary();
    renderResourceMatch();
  }

  /* ------------------------------------------------------------------ *
   * 章节子集导出、CLI 交接与 YAML 导出动作
   * ------------------------------------------------------------------ */

  function sectionAliasesForModel(model) {
    if (!model || typeof model !== "object") {
      return [];
    }
    if (model.rooms && typeof model.rooms === "object" && !Array.isArray(model.rooms)) {
      return Object.keys(model.rooms);
    }
    if (typeof model.room === "string" && model.room) {
      return [model.room];
    }
    return [];
  }

  function renderSectionRooms() {
    var host = byId("sectionRooms");
    if (!host) {
      return;
    }
    clear(host);
    var aliases = sectionAliasesForModel(state.model);
    if (state.sectionSelected === null || state.sectionSelected === undefined) {
      state.sectionSelected = {};
      aliases.forEach(function (alias) {
        state.sectionSelected[alias] = true;
      });
    } else {
      Object.keys(state.sectionSelected).forEach(function (key) {
        if (aliases.indexOf(key) < 0) {
          delete state.sectionSelected[key];
        }
      });
    }
    if (!aliases.length) {
      host.appendChild(el("p", {
        className: "hint",
        text: state.model ? "当前模型没有可导出的房间别名。" : "尚未载入模型。"
      }));
      return;
    }
    aliases.forEach(function (alias) {
      var roomName = state.model && state.model.rooms && typeof state.model.rooms[alias] === "string"
        ? state.model.rooms[alias] : "";
      var checkbox = el("input", {
        type: "checkbox",
        value: alias,
        checked: !!state.sectionSelected[alias],
        attrs: {"aria-label": "选择房间章节 " + alias}
      });
      checkbox.addEventListener("change", function () {
        state.sectionSelected[alias] = checkbox.checked;
      });
      var label = el("label", {className: "checkbox-field"});
      label.appendChild(checkbox);
      label.appendChild(el("span", {text: alias + (roomName ? "（" + roomName + "）" : "")}));
      host.appendChild(label);
    });
  }

  function clearSectionPreview(message) {
    state.sectionText = null;
    var preview = byId("sectionPreview");
    if (preview) {
      preview.textContent = "";
    }
    var download = byId("downloadSection");
    if (download) {
      download.hidden = true;
    }
    var warnings = byId("sectionWarnings");
    if (warnings) {
      clear(warnings);
      if (message) {
        warnings.appendChild(el("li", {text: message}));
      }
    }
  }

  function buildSectionPreview() {
    if (!state.model) {
      setStatus("尚未载入模型，无法生成章节子集。", "warn");
      return;
    }
    if (!M || typeof M.exportSection !== "function") {
      setStatus("模型函数 exportSection 不可用。", "error");
      return;
    }
    var aliases = sectionAliasesForModel(state.model);
    if (state.sectionSelected === null || state.sectionSelected === undefined) {
      state.sectionSelected = {};
      aliases.forEach(function (alias) {
        state.sectionSelected[alias] = true;
      });
    }
    var selected = aliases.filter(function (alias) {
      return !!state.sectionSelected[alias];
    });
    var result;
    try {
      result = M.exportSection(state.model, selected);
    } catch (err) {
      setStatus("生成章节子集失败：" + (err && err.message ? err.message : String(err)), "error");
      return;
    }
    var warnings = result && Array.isArray(result.warnings) ? result.warnings.slice() : [];
    renderWarningList(byId("sectionWarnings"), warnings);
    var preview = byId("sectionPreview");
    var download = byId("downloadSection");
    if (preview) {
      preview.textContent = "";
    }
    if (download) {
      download.hidden = true;
    }
    state.sectionText = null;
    setStatus("正在校验章节子集预览…", "");
    apiJson("POST", "/api/export", {model: result.model}).then(function (data) {
      if (data.ok && typeof data.text === "string") {
        state.sectionText = data.text;
        if (preview) {
          preview.textContent = data.text;
        }
        if (download) {
          download.hidden = false;
        }
        setStatus(warnings.length
          ? "章节子集预览已生成（" + warnings.length + " 条警告，请核对）。"
          : "章节子集预览已生成。", warnings.length ? "warn" : "ok");
      } else {
        state.sectionText = null;
        (data.errors || []).forEach(function (err) {
          warnings.push((err.code ? "[" + err.code + "] " : "") +
            (err.field ? err.field + "：" : "") + (err.message || ""));
        });
        renderWarningList(byId("sectionWarnings"), warnings);
        if (preview) {
          preview.textContent = typeof data.text === "string" ? data.text : "";
        }
        if (download) {
          download.hidden = true;
        }
        setStatus("章节子集未通过校验，请查看警告。", "error");
      }
    }).catch(function (err) {
      showNetworkError("章节子集导出失败", err);
    });
  }

  function currentCliPath() {
    return state.fileName ? state.fileName : "<defn.yaml>";
  }

  function cliCommands() {
    if (!M || typeof M.cliHandoff !== "function") {
      return [];
    }
    var mode = state.project && state.project.mode ? state.project.mode : "demo";
    return M.cliHandoff(currentCliPath(), mode);
  }

  function renderCliHandoff() {
    var pre = byId("cliHandoff");
    if (!pre) {
      return;
    }
    var commands = cliCommands();
    pre.textContent = commands.join("\n");
    var raw = currentCliPath();
    if (M && typeof M.shellQuote === "function") {
      pre.title = "目标路径（shell 引号形式）：" +
        (raw === "<defn.yaml>" ? raw : M.shellQuote(raw));
    }
  }

  function copyCliCommands() {
    var commands = cliCommands();
    if (!commands.length) {
      setStatus("CLI 命令不可用。", "error");
      return;
    }
    var text = commands.join("\n");
    renderCliHandoff();
    copyText(text).then(function () {
      setStatus("已复制 CLI 命令到剪贴板（占位 <game.ios> 请按前台环境替换）。", "ok");
    }).catch(function (err) {
      showNetworkError("复制 CLI 命令失败", err);
    });
  }

  function handleDownloadExport() {
    freshExport().then(function (data) {
      if (!data.ok || typeof data.text !== "string") {
        setStatus("导出校验失败，未下载 YAML。", "error");
        return;
      }
      state.baselineText = data.text;
      renderDraftDiff();
      updateDirty();
      var base = safeFileBase(state.model.patch_id) ||
        safeFileBase(state.fileName) || "definition";
      downloadText(base + ".yaml", data.text, "application/yaml;charset=utf-8");
      setStatus("已下载导出 YAML：" + base + ".yaml。", "ok");
    }).catch(function (err) {
      showNetworkError("下载导出 YAML 失败", err);
    });
  }

  function handleCopyExport() {
    freshExport().then(function (data) {
      if (!data.ok || typeof data.text !== "string") {
        setStatus("导出校验失败，未复制 YAML。", "error");
        return;
      }
      return copyText(data.text).then(function () {
        state.baselineText = data.text;
        renderDraftDiff();
        updateDirty();
        setStatus("已复制导出 YAML 到剪贴板。", "ok");
      });
    }).catch(function (err) {
      showNetworkError("复制导出 YAML 失败", err);
    });
  }

  /* ------------------------------------------------------------------ *
   * 模型载入（工程文件 / 本地文件 / 演示 / 草稿）
   * ------------------------------------------------------------------ */

  function loadModelState(model, baselineText, opts) {
    opts = opts || {};
    state.model = M.clone(model);
    state.baselineText = typeof baselineText === "string" ? baselineText : "";
    var bound = opts.diskBound === true &&
      typeof opts.name === "string" && opts.name.length > 0;
    state.diskBound = bound;
    state.fileName = bound ? opts.name : null;
    state.baseSha = bound && typeof opts.baseSha === "string"
      ? opts.baseSha : null;
    state.unboundReason = bound ? "" : (
      typeof opts.unboundReason === "string" && opts.unboundReason
        ? opts.unboundReason
        : "当前模型未绑定磁盘文件（仅草稿）；写回前请先从工程文件列表打开目标文件");
    state.cleanModelJson = bound ? JSON.stringify(state.model) : null;
    if (!bound && state.project) {
      state.project.active = null;
    }
    state.undoStack = [];
    state.redoStack = [];
    state.latestExport = null;
    state.draftText = null;
    state.exportPending = false;
    state.exportSeq += 1;
    if (state.exportTimer) {
      clearTimeout(state.exportTimer);
      state.exportTimer = null;
    }
    state.saving = false;
    state.conflict = null;
    state.sectionSelected = null;
    state.sectionText = null;
    var conflictPanel = byId("conflictPanel");
    if (conflictPanel) {
      conflictPanel.hidden = true;
    }
    clearSectionPreview();
    var yamlInput = byId("yamlInput");
    if (yamlInput) {
      yamlInput.value = state.baselineText;
    }
    var validation = opts.validation;
    if (!validation) {
      validation = {
        ok: true,
        version: state.model.schema === V2_SCHEMA ? "v2" : (state.model.schema === V1_SCHEMA ? "v1" : "?"),
        schema: state.model.schema || null,
        errors: [],
        stage: "complete",
        defn_sha256: null,
        read_only: state.model.schema === V1_SCHEMA,
        migration: null
      };
    }
    showValidation(validation);
    onAuthoringModelChanged();
    onVisualModelChanged();
    renderAll();
    scheduleExportPreview(true);
  }

  function loadDemoModel() {
    if (!state.meta) {
      setStatus("工作台信息尚未就绪，无法载入演示示例。", "warn");
      return;
    }
    var demo = state.meta.demo_model;
    var demoText = state.meta.demo_text;
    if (!demo || typeof demo !== "object") {
      setStatus("服务端 meta 没有可用的演示模型。", "error");
      return;
    }
    var opts = {
      diskBound: false,
      unboundReason: "离线演示示例未绑定磁盘文件；写回前请先从工程文件列表打开目标文件",
      validation: {
        ok: true,
        version: demo.schema === V1_SCHEMA ? "v1" : "v2",
        schema: demo.schema || V2_SCHEMA,
        errors: [],
        stage: "complete",
        defn_sha256: null,
        read_only: demo.schema === V1_SCHEMA,
        migration: null
      }
    };
    loadModelState(demo, typeof demoText === "string" ? demoText : "", opts);
    setStatus("已载入离线演示示例（未绑定磁盘草稿，不会覆盖工程文件）。", "ok");
  }

  function loadLocalFile(file) {
    readFileText(file).then(function (text) {
      var input = byId("yamlInput");
      if (input) {
        input.value = text;
      }
      return validateTextApi(text).then(function (result) {
        if (result.ok) {
          var sameName = state.project && state.project.mode === "project" &&
            (state.projectFiles || []).some(function (entry) {
              return entry && entry.name === file.name;
            });
          loadModelState(result.model, text, {
            validation: result,
            diskBound: false,
            unboundReason: "本地文件 " + file.name +
              " 为未绑定草稿（不会覆盖磁盘）；写回前请从工程文件列表打开目标文件"
          });
          if (sameName) {
            setStatus("本地文件 " + file.name +
              " 与工程内文件同名：已按未绑定草稿载入（不会覆盖磁盘）；" +
              "请从工程文件列表打开该文件后再写回。", "warn");
          } else {
            setStatus("已从本地文件读取并载入模型：" + file.name +
              "（未绑定草稿；写回前请先从工程文件列表打开目标文件）。", "warn");
          }
        } else {
          state.lastValidation = result;
          showValidation(result);
          setStatus("本地文件未通过同源校验（" + (result.stage || "?") +
            "），YAML 原文已保留，当前模型未替换。", "error");
        }
      });
    }).catch(function (err) {
      showNetworkError("读取本地 YAML 失败", err);
    });
  }

  function openServerFile(name) {
    if (!name) {
      setStatus("缺少要打开的文件名。", "warn");
      return Promise.resolve();
    }
    setStatus("正在读取文件 " + name + "…", "");
    return apiJson("GET", "/api/file?name=" + encodeURIComponent(name)).then(function (data) {
      if (!data || data.ok !== true || typeof data.text !== "string") {
        throw new Error(data && data.error ? data.error : "读取文件失败");
      }
      var input = byId("yamlInput");
      if (input) {
        input.value = data.text;
      }
      return validateTextApi(data.text).then(function (result) {
        if (result.ok) {
          loadModelState(result.model, data.text, {
            validation: result,
            diskBound: true,
            name: data.name || name,
            baseSha: data.sha256
          });
          state.project.active = data.name || name;
          renderProjectInfo();
          renderProjectFiles();
          setStatus("已打开工程文件 " + (data.name || name) + "。", "ok");
        } else {
          state.lastValidation = result;
          showValidation(result);
          setStatus("文件 " + (data.name || name) + " 未通过同源校验（" +
            (result.stage || "?") + "），原文已保留，未载入模型。", "error");
        }
      });
    }).catch(function (err) {
      showNetworkError("打开工程文件失败", err);
    });
  }

  function validateDraft(loadIntoModel) {
    var input = byId("yamlInput");
    var text = input ? input.value : "";
    setStatus("正在提交草稿文本做同源校验…", "");
    return validateTextApi(text).then(function (result) {
      showValidation(result);
      if (loadIntoModel) {
        if (result.ok) {
          loadModelState(result.model, text, {
            validation: result,
            diskBound: false,
            unboundReason: "草稿校验载入的模型未绑定磁盘文件；写回前请从工程文件列表打开目标文件"
          });
          setStatus("已从草稿载入模型（" + (result.version || "?") + " · " +
            (result.schema || "—") + "；未绑定磁盘草稿，写回前请先打开工程文件）。", "ok");
        } else {
          setStatus("草稿未通过校验（" + (result.stage || "?") +
            "），原文与当前模型保持不动。", "error");
        }
      } else if (result.ok) {
        setStatus("草稿校验通过（" + (result.version || "?") + " · " +
          (result.schema || "—") + "）。", "ok");
      } else {
        setStatus("草稿校验失败（" + (result.stage || "?") + " 阶段，共 " +
          ((result.errors || []).length) + " 个错误）。", "error");
      }
      return result;
    }).catch(function (err) {
      showNetworkError("校验草稿失败", err);
    });
  }

  /* ------------------------------------------------------------------ *
   * 会话 JSON 与回执 JSON
   * ------------------------------------------------------------------ */

  function buildSessionObject() {
    var meta = state.meta || {};
    var options = {
      resource_query: state.resources.query,
      resource_type: state.resources.type,
      selected_resources: selectedResourceIds(),
      section_rooms: state.sectionSelected
        ? Object.keys(state.sectionSelected).filter(function (key) {
          return !!state.sectionSelected[key];
        })
        : []
    };
    return {
      schema: meta.session_schema || "deterline.workbench-session/v1",
      tool_version: meta.tool_version || "unknown",
      opened: {
        mode: state.project.mode,
        target: state.project.target,
        name: state.fileName,
        active: state.project.active
      },
      options: options,
      activeTab: state.activeTab,
      model: M.clone(state.model)
    };
  }

  function exportSession() {
    if (!state.model) {
      setStatus("尚未载入模型，无法导出会话。", "warn");
      return;
    }
    var payload = buildSessionObject();
    var text = JSON.stringify(payload, null, 2) + "\n";
    var base = safeFileBase(state.model.patch_id) || "workbench_session";
    downloadText(base + "_session.json", text, "application/json;charset=utf-8");
    setStatus("已导出会话 JSON（含 schema / tool_version / opened / options / activeTab / model）。", "ok");
  }

  function applySessionOptions(options) {
    if (!options || typeof options !== "object" || Array.isArray(options)) {
      return;
    }
    if (typeof options.resource_query === "string") {
      state.resources.query = options.resource_query;
      var search = byId("resourceSearch");
      if (search) {
        search.value = options.resource_query;
      }
    }
    if (typeof options.resource_type === "string") {
      state.resources.type = options.resource_type;
      var filter = byId("resourceTypeFilter");
      if (filter) {
        filter.value = options.resource_type;
      }
    }
    if (Array.isArray(options.selected_resources)) {
      state.resources.selected = {};
      options.selected_resources.forEach(function (id) {
        if (id !== null && id !== undefined) {
          state.resources.selected[String(id)] = true;
        }
      });
    }
    if (Array.isArray(options.section_rooms)) {
      state.sectionSelected = {};
      var aliases = sectionAliasesForModel(state.model);
      options.section_rooms.forEach(function (alias) {
        alias = String(alias);
        if (aliases.indexOf(alias) >= 0) {
          state.sectionSelected[alias] = true;
        }
      });
      renderSectionRooms();
    }
    state.resources.page = 1;
    renderResources();
  }

  function importSessionFile(file) {
    readFileText(file).then(function (text) {
      var parsed;
      try {
        parsed = JSON.parse(text);
      } catch (err) {
        throw new Error("JSON 解析失败：" + (err && err.message ? err.message : String(err)));
      }
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("会话 JSON 必须是对象");
      }
      var expected = (state.meta && state.meta.session_schema) ||
        "deterline.workbench-session/v1";
      if (parsed.schema !== expected) {
        throw new Error("会话 schema 不匹配（需要 " + expected + "，收到 " +
          JSON.stringify(parsed.schema) + "）");
      }
      if (!parsed.model || typeof parsed.model !== "object" || Array.isArray(parsed.model)) {
        throw new Error("会话缺少 model 对象");
      }
      return apiJson("POST", "/api/export", {model: parsed.model}).then(function (result) {
        if (!result.ok) {
          showValidation(result);
          var messages = (result.errors || []).map(function (err) {
            return err.message || "";
          });
          throw new Error("会话模型未通过同源校验" +
            (messages.length ? "：" + messages.join("；") : ""));
        }
        loadModelState(result.model || parsed.model, result.text || "", {
          validation: result,
          diskBound: false,
          unboundReason: "会话导入的模型未绑定磁盘文件；写回前请从工程文件列表打开目标文件"
        });
        applySessionOptions(parsed.options);
        if (typeof parsed.activeTab === "string" &&
            TAB_ORDER.indexOf(parsed.activeTab) >= 0) {
          selectTab(parsed.activeTab, false);
        }
        setStatus("已导入会话 JSON：模型与选项已载入（当前工作已替换；" +
          "磁盘绑定已解除，写回前请先从工程文件列表打开目标文件）。", "ok");
      });
    }).catch(function (err) {
      setStatus("导入会话失败：" +
        (err && err.message ? err.message : String(err)) +
        "（当前工作未被清空）", "error");
    });
  }

  function renderReceiptResults(results) {
    var host = byId("receiptSummary");
    if (!host) {
      return;
    }
    clear(host);
    results.forEach(function (entry) {
      var summary = entry.summary;
      var item = el("div", {
        className: "receipt-item",
        attrs: {
          "data-ok": summary.ok ? "true" : "false",
          "data-file": entry.file
        }
      });
      item.appendChild(el("strong", {
        text: entry.file + " · " + (summary.stage || "unrecognized") +
          (summary.ok ? " · 通过" : " · 失败/未识别")
      }));
      item.appendChild(el("p", {
        className: "field-hint",
        text: "schema: " + (summary.schema || "（无）") +
          " · patch_id: " + (summary.patch_id || "（无）")
      }));
      if (summary.ops && summary.ops.length) {
        item.appendChild(el("p", {text: "ops: " + summary.ops.join(", ")}));
      }
      if (summary.warnings && summary.warnings.length) {
        var warningList = el("ul", {className: "warning-list"});
        summary.warnings.forEach(function (warning) {
          warningList.appendChild(el("li", {text: warning}));
        });
        item.appendChild(warningList);
      }
      var detail = {
        schema: summary.schema,
        stage: summary.stage,
        ok: summary.ok,
        patch_id: summary.patch_id,
        ops: summary.ops,
        warnings: summary.warnings,
        evidence: summary.evidence
      };
      item.appendChild(el("pre", {text: JSON.stringify(detail, null, 2)}));
      host.appendChild(item);
    });
  }

  function handleReceiptFiles(fileList) {
    var files = Array.prototype.slice.call(fileList || []);
    if (!files.length) {
      return;
    }
    Promise.all(files.map(function (file) {
      return readFileText(file).then(function (text) {
        return {file: file.name, summary: M.receiptSummary(text)};
      }).catch(function (err) {
        return {
          file: file.name,
          summary: {
            schema: null,
            stage: "unrecognized",
            ok: false,
            ops: [],
            warnings: ["读取失败：" + (err && err.message ? err.message : String(err))],
            evidence: {},
            patch_id: null
          }
        };
      });
    })).then(function (results) {
      state.receipts = results;
      renderReceiptResults(results);
      var failures = results.filter(function (entry) {
        return !entry.summary.ok || entry.summary.stage === "unrecognized";
      }).length;
      if (failures) {
        setStatus("回执导入完成：" + results.length + " 项，其中 " + failures +
          " 项失败或无法识别（详见回执区）。", "warn");
      } else {
        setStatus("回执导入完成：" + results.length + " 项，全部可识别。", "ok");
      }
    });
  }

  /* ------------------------------------------------------------------ *
   * 写回、冲突选择
   * ------------------------------------------------------------------ */

  function showConflict(conflict) {
    state.conflict = conflict;
    var panel = byId("conflictPanel");
    if (panel) {
      panel.hidden = !conflict;
    }
    if (conflict) {
      selectTab("export", false);
      renderDiffInto(byId("conflictDiff"), conflict.serverText || "", conflict.draftText || "");
      setStatus((conflict.error || "写回冲突：磁盘文件已被外部修改") +
        "（服务端 sha256 " +
        String(conflict.serverSha || "").slice(0, 12) +
        "…）。请选择保留我的草稿或载入磁盘版本。", "warn");
    }
    updateSaveButton();
  }

  function keepDraftOnConflict() {
    if (!state.conflict) {
      return;
    }
    var conflict = state.conflict;
    state.baseSha = conflict.serverSha;
    state.baselineText = conflict.serverText || "";
    state.conflict = null;
    var panel = byId("conflictPanel");
    if (panel) {
      panel.hidden = true;
    }
    renderDraftDiff();
    updateDirty();
    updateSaveButton();
    setStatus("已保留当前草稿，并把写回基线更新到磁盘当前版本；可再次点击“写回文件”覆盖磁盘。", "warn");
  }

  function loadServerOnConflict() {
    if (!state.conflict) {
      return;
    }
    var conflict = state.conflict;
    setStatus("正在校验磁盘版本…", "");
    validateTextApi(conflict.serverText || "").then(function (result) {
      if (!result.ok) {
        showValidation(result);
        setStatus("磁盘版本未通过同源校验（" + (result.stage || "?") +
          "），未载入；已保留当前草稿与冲突面板。", "error");
        return;
      }
      state.conflict = null;
      var panel = byId("conflictPanel");
      if (panel) {
        panel.hidden = true;
      }
      loadModelState(result.model, conflict.serverText || "", {
        validation: result,
        diskBound: true,
        name: state.fileName,
        baseSha: conflict.serverSha
      });
      setStatus("已载入磁盘版本并同步基线。", "ok");
    }).catch(function (err) {
      showNetworkError("载入磁盘版本失败", err);
    });
  }

  function saveCurrent() {
    if (!state.model) {
      setStatus("尚未载入模型，无法写回。", "warn");
      return;
    }
    if (!state.project || !state.project.writable) {
      setStatus("demo 模式禁止写盘；请用 --value 打开定义文件或工程目录后重开工作台。", "error");
      return;
    }
    if (isModelReadOnly()) {
      setStatus("v1 定义只读，不能写回；请使用迁移预览或先在外部迁移为 v2。", "error");
      return;
    }
    if (!isDiskBound()) {
      setStatus(unboundReasonText() +
        "（本地导入/演示/会话草稿不会写回磁盘；请在工程页从工程文件列表打开目标文件，或先打开目标文件再编辑）",
        "error");
      return;
    }
    var mode = state.project.mode;
    var name = state.fileName ||
      (mode === "file"
        ? (state.project.name || state.project.active)
        : state.project.active);
    if (!name) {
      setStatus(unboundReasonText(), "error");
      return;
    }
    state.saving = true;
    updateSaveButton();
    setStatus("正在生成导出文本并写回 " + name + "…", "");
    freshExport().then(function (exportData) {
      if (!exportData.ok || typeof exportData.text !== "string") {
        state.saving = false;
        updateSaveButton();
        setStatus("导出校验失败，未写回；当前草稿已保留，可修正后重试。", "error");
        return null;
      }
      var text = exportData.text;
      return apiCall("POST", "/api/file?name=" + encodeURIComponent(name), {
        text: text,
        expected_sha256: state.baseSha === undefined ? null : state.baseSha
      }, {"X-Deterline-Workbench": "1"}).then(function (resp) {
        var body = resp.data || {};
        if (body.conflict === true ||
            (resp.status === 409 && ("server_text" in body ||
              "server_sha256" in body))) {
          state.saving = false;
          updateSaveButton();
          showConflict({
            serverText: body.server_text,
            serverSha: body.server_sha256,
            draftText: text,
            name: name,
            error: body.error
          });
          return null;
        }
        if (resp.status < 200 || resp.status >= 300 || body.ok !== true) {
          state.saving = false;
          updateSaveButton();
          setStatus("写回失败：" + (body.error || ("HTTP " + resp.status)) +
            "；当前草稿已保留，可重试。", "error");
          return null;
        }
        state.baseSha = body.sha256 || null;
        state.baselineText = text;
        state.fileName = body.name || name;
        state.diskBound = true;
        state.unboundReason = "";
        state.project.active = state.fileName;
        state.cleanModelJson = JSON.stringify(state.model);
        state.saving = false;
        state.conflict = null;
        var panel = byId("conflictPanel");
        if (panel) {
          panel.hidden = true;
        }
        updateDirty();
        renderProjectInfo();
        renderAll();
        setStatus("已写回 " + state.fileName + "（" + (body.bytes || text.length) +
          " 字节，sha256 " + String(state.baseSha || "").slice(0, 12) + "…）。", "ok");
        return refreshProjectFiles().catch(function () {
          return null;
        });
      });
    }).catch(function (err) {
      state.saving = false;
      updateSaveButton();
      showNetworkError("写回失败（当前草稿已保留，可重试）", err);
    });
  }

  /* ------------------------------------------------------------------ *
   * D03 可视推演（只读请求；无自动写盘）
   * ------------------------------------------------------------------ */

  function visualMeta() {
    var meta = state.meta;
    if (meta && meta.visual && typeof meta.visual === "object") {
      return meta.visual;
    }
    return VISUAL_FALLBACK_META;
  }

  function visualRequestSchema() {
    var meta = visualMeta();
    return (meta && typeof meta.request_schema === "string" && meta.request_schema)
      ? meta.request_schema : VISUAL_FALLBACK_META.request_schema;
  }

  function visualModelRooms() {
    var model = state.model;
    if (!model || typeof model !== "object") {
      return [];
    }
    if (model.rooms && typeof model.rooms === "object" &&
        !Array.isArray(model.rooms)) {
      return Object.keys(model.rooms);
    }
    if (typeof model.room === "string" && model.room) {
      return [model.room];
    }
    return [];
  }

  function visualModelDoors() {
    var model = state.model;
    if (!model || typeof model !== "object" || !model.doors ||
        typeof model.doors !== "object" || Array.isArray(model.doors)) {
      return [];
    }
    return Object.keys(model.doors);
  }

  function visualModelNpcs() {
    var model = state.model;
    if (!model || typeof model !== "object" || !model.npcs ||
        typeof model.npcs !== "object" || Array.isArray(model.npcs)) {
      return [];
    }
    return Object.keys(model.npcs).filter(function (nid) {
      return model.npcs[nid] && typeof model.npcs[nid] === "object";
    });
  }

  function visualRoomName(alias) {
    var model = state.model;
    if (model && model.rooms && typeof model.rooms === "object") {
      if (model.rooms[alias] !== undefined && model.rooms[alias] !== null) {
        return String(model.rooms[alias]);
      }
    }
    return "";
  }

  function visualNpcSpec(nid) {
    var model = state.model;
    if (model && model.npcs && model.npcs[nid] &&
        typeof model.npcs[nid] === "object") {
      return model.npcs[nid];
    }
    return null;
  }

  function visualDoorSpec(did) {
    var model = state.model;
    if (model && model.doors && model.doors[did] &&
        typeof model.doors[did] === "object") {
      return model.doors[did];
    }
    return null;
  }

  function visualTruncate(text, maxLen) {
    var s = text === null || text === undefined ? "" : String(text);
    var n = Number(maxLen);
    if (!isFinite(n) || n < 1) {
      n = 24;
    }
    if (s.length <= n) {
      return s;
    }
    return s.slice(0, n) + "…";
  }

  function visualSummarizeValue(value, maxLen) {
    if (value === null || value === undefined) {
      return "—";
    }
    var text;
    if (typeof value === "string") {
      text = value;
    } else if (typeof value === "number" || typeof value === "boolean") {
      text = String(value);
    } else {
      try {
        text = JSON.stringify(value);
      } catch (err) {
        text = "[无法展示的值]";
      }
    }
    text = String(text).replace(/\s+/g, " ");
    return visualTruncate(text, maxLen || 160);
  }

  function visualNumber(value) {
    var n = Number(value);
    return isFinite(n) ? n : null;
  }

  function visualIntegerText(text, minimum) {
    var raw = String(text === null || text === undefined ? "" : text).trim();
    if (!raw) {
      return {empty: true, valid: true, value: null};
    }
    if (!/^-?\d+$/.test(raw)) {
      return {empty: false, valid: false, value: null};
    }
    var n = Number(raw);
    if (!isFinite(n) || Math.floor(n) !== n) {
      return {empty: false, valid: false, value: null};
    }
    if (typeof minimum === "number" && n < minimum) {
      return {empty: false, valid: false, value: null};
    }
    return {empty: false, valid: true, value: n};
  }

  function visualParseJsonText(text, label) {
    var raw = String(text === null || text === undefined ? "" : text).trim();
    if (!raw) {
      return {empty: true, ok: true, value: undefined};
    }
    try {
      return {empty: false, ok: true, value: JSON.parse(raw)};
    } catch (err) {
      return {
        empty: false,
        ok: false,
        error: label + " JSON 解析失败：" +
          (err && err.message ? err.message : String(err))
      };
    }
  }

  function visualNow() {
    if (root.performance && typeof root.performance.now === "function") {
      return root.performance.now();
    }
    return Date.now();
  }

  function visualSafeFilename(base, suffix) {
    var stem = safeFileBase(base) || "visual";
    stem = stem.replace(/[^A-Za-z0-9_.-]+/g, "_").replace(/^_+|_+$/g, "");
    if (!stem) {
      stem = "visual";
    }
    return stem + (suffix || "");
  }

  function svgEl(tag, attrs, children) {
    var node = document.createElementNS(VISUAL_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (name) {
        if (attrs[name] !== undefined && attrs[name] !== null) {
          node.setAttribute(name, String(attrs[name]));
        }
      });
    }
    if (children !== undefined && children !== null) {
      appendChildren(node, children);
    }
    return node;
  }

  function visualSetControlValue(node, value) {
    if (!node) {
      return;
    }
    var next = value === null || value === undefined ? "" : String(value);
    if (document.activeElement === node) {
      return;
    }
    if (node.value !== next) {
      node.value = next;
    }
  }

  function fillVisualSelect(select, items, current, placeholder) {
    if (!select) {
      return;
    }
    clear(select);
    var cur = current === null || current === undefined ? "" : String(current);
    var found = false;
    if (placeholder) {
      select.appendChild(el("option", {
        value: placeholder.value === undefined ? "" : String(placeholder.value),
        text: placeholder.text
      }));
      if (String(placeholder.value === undefined ? "" : placeholder.value) === cur) {
        found = true;
      }
    }
    (Array.isArray(items) ? items : []).forEach(function (item) {
      if (!item || item.value === undefined || item.value === null) {
        return;
      }
      var value = String(item.value);
      select.appendChild(el("option", {
        value: value,
        text: item.text !== undefined && item.text !== null
          ? String(item.text) : value
      }));
      if (value === cur) {
        found = true;
      }
    });
    if (!found && cur) {
      select.appendChild(el("option", {
        value: cur,
        text: cur + "（未知/当前值）"
      }));
    }
    select.value = cur;
  }

  function visualStatusBadge(status, customLabel) {
    var label = customLabel !== undefined
      ? customLabel : M.visualStatusLabel(status);
    var glyph = M.visualStatusGlyph(status);
    var span = el("span", {className: "visual-badge " + String(status || "")});
    span.appendChild(el("span", {
      className: "visual-badge-glyph",
      text: glyph
    }));
    span.appendChild(el("span", {text: priorText(label)}));
    return span;
  }

  function priorText(value) {
    return value === null || value === undefined ? "" : String(value);
  }

  function visualStatusBadgeNode(status, customLabel) {
    var key = String(status === null || status === undefined ? "" : status)
      .trim().toLowerCase();
    var label = customLabel !== undefined
      ? String(customLabel)
      : (M.visualStatusLabel ? M.visualStatusLabel(key) : key);
    var glyph = M.visualStatusGlyph ? M.visualStatusGlyph(key) : "?";
    var span = el("span", {className: "visual-badge " + key});
    span.appendChild(el("span", {className: "visual-badge-glyph", text: glyph}));
    span.appendChild(document.createTextNode(" "));
    span.appendChild(el("span", {text: label}));
    return span;
  }

  /* ------------------------------------------------------------------ *
   * 偏好（仅通用选择，不存模型/草稿/文件内容；patch 切换时按当前模型校验）
   * ------------------------------------------------------------------ */

  function visualCollectPrefs() {
    var v = state.visual;
    var prefs = {
      kind: v.kind,
      language: v.text.language,
      font: v.text.font,
      startRoom: v.route.start,
      goals: v.route.goals.slice(),
      closedDoors: v.route.closedDoors.slice(),
      room: v.room.room,
      npc: v.text.npc,
      sessionNpc: v.session.npc,
      sessionRoom: v.session.room,
      stage: v.receipt.stage,
      collapsedGroups: v.route.collapse.slice()
    };
    var lw = visualIntegerText(v.text.lineWidth, 1);
    if (!lw.empty && lw.valid) {
      prefs.lineWidth = lw.value;
    }
    if (v.highlight) {
      prefs.highlight = v.highlight;
    }
    var vp = v.room.viewport;
    var vx = visualIntegerText(vp.x, null);
    var vy = visualIntegerText(vp.y, null);
    var vw = visualIntegerText(vp.w, 1);
    var vh = visualIntegerText(vp.h, 1);
    if (!vx.empty && vx.valid && !vy.empty && vy.valid &&
        !vw.empty && vw.valid && !vh.empty && vh.valid) {
      prefs.viewport = {x: vx.value, y: vy.value, w: vw.value, h: vh.value};
    }
    return prefs;
  }

  function saveVisualPrefs() {
    try {
      if (!root.localStorage || !M.visualPrefsSerialize) {
        return;
      }
      root.localStorage.setItem(
        VISUAL_PREFS_KEY, M.visualPrefsSerialize(visualCollectPrefs()));
    } catch (err) {
      /* quota / 禁用 localStorage：忽略，不影响推演 */
    }
  }

  function visualApplyPrefs(prefs) {
    if (!prefs || typeof prefs !== "object") {
      return;
    }
    var v = state.visual;
    if (typeof prefs.kind === "string" &&
        ["route", "room", "session", "text", "diff", "receipt"].indexOf(prefs.kind) >= 0) {
      v.kind = prefs.kind;
    }
    if (prefs.language === "zh" || prefs.language === "en" ||
        prefs.language === "mixed") {
      v.text.language = prefs.language;
    }
    if (prefs.font === "typer31_cjk" || prefs.font === "pixel_ascii") {
      v.text.font = prefs.font;
    }
    if (typeof prefs.lineWidth === "number") {
      v.text.lineWidth = String(prefs.lineWidth);
    }
    if (typeof prefs.startRoom === "string") {
      v.route.start = prefs.startRoom;
    }
    if (Array.isArray(prefs.goals)) {
      v.route.goals = prefs.goals.slice();
    }
    if (Array.isArray(prefs.closedDoors)) {
      v.route.closedDoors = prefs.closedDoors.slice();
    }
    if (typeof prefs.room === "string") {
      v.room.room = prefs.room;
    }
    if (typeof prefs.npc === "string") {
      v.text.npc = prefs.npc;
    }
    if (typeof prefs.sessionNpc === "string") {
      v.session.npc = prefs.sessionNpc;
    }
    if (typeof prefs.sessionRoom === "string") {
      v.session.room = prefs.sessionRoom;
    }
    if (prefs.stage === "all" || prefs.stage === "build" ||
        prefs.stage === "apply" || prefs.stage === "undo") {
      v.receipt.stage = prefs.stage;
    }
    if (Array.isArray(prefs.collapsedGroups)) {
      v.route.collapse = prefs.collapsedGroups.slice();
    }
    if (typeof prefs.highlight === "string") {
      v.highlight = prefs.highlight;
    }
    if (prefs.viewport && typeof prefs.viewport === "object") {
      v.room.viewport = {
        x: String(prefs.viewport.x),
        y: String(prefs.viewport.y),
        w: String(prefs.viewport.w),
        h: String(prefs.viewport.h)
      };
    }
  }

  function loadVisualPrefs() {
    try {
      if (!root.localStorage || !M.visualPrefsParse) {
        return;
      }
      var raw = root.localStorage.getItem(VISUAL_PREFS_KEY);
      if (!raw) {
        return;
      }
      visualApplyPrefs(M.visualPrefsParse(raw));
    } catch (err) {
      /* localStorage 禁用或内容损坏：回落默认偏好 */
    }
  }

  function sanitizeVisualSelectionsForModel() {
    var v = state.visual;
    if (!v || !state.model || typeof state.model !== "object") {
      return;
    }
    var rooms = visualModelRooms();
    var doors = visualModelDoors();
    var npcs = visualModelNpcs();
    if (v.route.start && rooms.indexOf(v.route.start) < 0) {
      v.route.start = "";
    }
    v.route.goals = v.route.goals.filter(function (g) {
      return rooms.indexOf(g) >= 0;
    });
    v.route.closedDoors = v.route.closedDoors.filter(function (d) {
      return doors.indexOf(d) >= 0;
    });
    if (v.room.room && rooms.indexOf(v.room.room) < 0) {
      v.room.room = "";
    }
    if (v.text.npc && npcs.indexOf(v.text.npc) < 0) {
      v.text.npc = "";
    }
    if (v.session.npc && npcs.indexOf(v.session.npc) < 0) {
      v.session.npc = "";
    }
    if (v.session.room && rooms.indexOf(v.session.room) < 0) {
      v.session.room = "";
    }
    if (v.room.selectedEntity) {
      v.room.selectedEntity = null;
    }
  }

  function visualDirtyHintText(message) {
    var hint = byId("visualDirtyHint");
    if (!hint) {
      return;
    }
    hint.textContent = message === undefined || message === null
      ? "" : String(message);
  }

  function markVisualDirty(message) {
    var v = state.visual;
    if (!v) {
      return;
    }
    v.seq += 1;
    v.busy = false;
    v.dirty = true;
    visualDirtyHintText(message ||
      "输入或模型已变化：点击「刷新当前视图」生成（不会自动写盘）。");
  }

  function onVisualModelChanged() {
    var v = state.visual;
    if (!v) {
      return;
    }
    v.seq += 1;
    v.busy = false;
    v.dirty = true;
    v.lastView = null;
    v.lastKind = null;
    v.text.activePreview = null;
    v.diff.highlight = null;
    sanitizeVisualSelectionsForModel();
    saveVisualPrefs();
    visualDirtyHintText("模型已变化：请点击「刷新当前视图」重新生成只读视图。");
    if (state.activeTab === "visual") {
      renderVisualControls();
      var result = byId("visualResult");
      if (result) {
        clear(result);
        result.appendChild(el("p", {
          className: "visual-empty",
          text: "模型已变化：旧结果已清除，请点击「刷新当前视图」。"
        }));
      }
    }
  }

  /* ------------------------------------------------------------------ *
   * 可视推演控件同步
   * ------------------------------------------------------------------ */

  function renderRouteGroupControls() {
    var host = byId("visualRouteCollapsed");
    if (!host) {
      return;
    }
    clear(host);
    var groups = [];
    var last = state.visual.lastView;
    if (last && last.kind === "route" && last.data) {
      var rg = last.data.room_graph || {};
      var tg = last.data.task_graph || {};
      var seen = {};
      (Array.isArray(rg.groups) ? rg.groups : []).forEach(function (group) {
        if (!group || typeof group !== "object") {
          return;
        }
        var gid = group.id !== undefined ? String(group.id)
          : (group.label !== undefined ? String(group.label) : "");
        if (!gid || seen[gid]) {
          return;
        }
        seen[gid] = true;
        groups.push({
          id: gid,
          count: Array.isArray(group.members) ? group.members.length : 0,
          source: "room"
        });
      });
      var taskStates = Array.isArray(tg.states) ? tg.states
        : (Array.isArray(tg.nodes) ? tg.nodes : []);
      visualNormalizeGroupList(tg.groups).forEach(function (group) {
        if (seen[group.id]) {
          return;
        }
        seen[group.id] = true;
        groups.push({
          id: group.id,
          count: group.members.length || group.member_refs.length ||
            taskStates.filter(function (n) {
              return n && String(n.group) === group.id;
            }).length,
          source: "task"
        });
      });
      taskStates.forEach(function (node) {
        if (!node || node.group === undefined || node.group === null) {
          return;
        }
        var gid = String(node.group);
        if (seen[gid]) {
          return;
        }
        seen[gid] = true;
        groups.push({id: gid, count: taskStates.filter(function (n) {
          return n && String(n.group) === gid;
        }).length, source: "task"});
      });
    }
    if (!groups.length) {
      host.appendChild(el("span", {
        className: "hint",
        text: "先刷新 route 视图以读取分组（无分组时显示 default 组）。"
      }));
      return;
    }
    groups.forEach(function (group) {
      var checked = state.visual.route.collapse.indexOf(group.id) >= 0;
      var checkbox = el("input", {
        type: "checkbox",
        checked: checked,
        attrs: {"aria-label": "折叠分组 " + group.id}
      });
      checkbox.addEventListener("change", function () {
        var list = state.visual.route.collapse.slice();
        var idx = list.indexOf(group.id);
        if (checkbox.checked && idx < 0) {
          list.push(group.id);
        } else if (!checkbox.checked && idx >= 0) {
          list.splice(idx, 1);
        }
        state.visual.route.collapse = list;
        saveVisualPrefs();
        var lastView = state.visual.lastView;
        if (lastView && lastView.kind === "route" && !state.visual.dirty) {
          markVisualDirty("折叠已在本地应用；刷新可同步服务端折叠视图。");
          renderVisualView(lastView, {fromCache: true});
        } else {
          markVisualDirty("折叠分组已变化：点击「刷新当前视图」同步。");
        }
      });
      var label = el("label", {className: "checkbox-field"});
      label.appendChild(checkbox);
      label.appendChild(el("span", {
        text: "▣ " + group.id + "（" + group.count + " 个节点）"
      }));
      host.appendChild(label);
    });
  }

  function renderSessionTraceList() {
    var host = byId("visualSessionTraceList");
    if (!host) {
      return;
    }
    clear(host);
    var trace = state.visual.session.trace;
    if (!trace.length) {
      host.appendChild(el("li", {
        className: "hint",
        text: "尚无事件：使用上方构造器添加 trigger / reenter / save / load。"
      }));
      return;
    }
    trace.forEach(function (event, index) {
      var li = el("li");
      li.appendChild(el("span", {
        className: "visual-trace-event",
        text: (index + 1) + ". " + sessionEventSummary(event)
      }));
      var del = el("button", {
        type: "button",
        className: "small-button secondary",
        text: "删除",
        attrs: {"aria-label": "删除第 " + (index + 1) + " 个事件"}
      });
      del.addEventListener("click", function () {
        state.visual.session.trace.splice(index, 1);
        markVisualDirty("trace 事件已变化：点击「从当前 trace 步进」或刷新。");
        renderSessionTraceList();
      });
      li.appendChild(del);
      host.appendChild(li);
    });
  }

  function sessionEventSummary(event) {
    if (!event || typeof event !== "object") {
      return "（无效事件）";
    }
    if (event.event === "trigger") {
      return "trigger npc=" + String(event.npc) +
        (event.answer ? " answer=" + event.answer : "");
    }
    if (event.event === "reenter") {
      return "reenter" + (event.room ? " room=" + event.room : "");
    }
    if (event.event === "save") {
      return "save";
    }
    if (event.event === "load") {
      return "load" + (event.code !== undefined && event.code !== null
        ? " code=" + event.code : "");
    }
    return String(event.event || "?");
  }

  function renderSessionAnswerState() {
    var select = byId("visualSessionAnswer");
    if (!select) {
      return;
    }
    var nid = state.visual.session.npc;
    var spec = nid ? visualNpcSpec(nid) : null;
    var isChoice = !!(spec && typeof spec.prompt === "string" &&
      spec.prompt.indexOf("\\C") >= 0);
    if (isChoice) {
      select.disabled = false;
      if (select.value !== "yes" && select.value !== "no") {
        select.value = "yes";
      }
      state.visual.session.answer = select.value;
    } else {
      select.value = "";
      select.disabled = true;
      state.visual.session.answer = "";
    }
  }

  function renderVisualControls() {
    var v = state.visual;
    if (!v) {
      return;
    }
    var kindSelect = byId("visualKind");
    if (kindSelect) {
      visualSetControlValue(kindSelect, v.kind);
    }
    var controls = document.querySelectorAll(".visual-controls[data-visual-kind]");
    Array.prototype.forEach.call(controls, function (node) {
      node.hidden = node.getAttribute("data-visual-kind") !== v.kind;
    });

    /* route */
    var roomAliases = visualModelRooms();
    var doorIds = visualModelDoors();
    var routeStart = byId("visualRouteStart");
    fillVisualSelect(routeStart, roomAliases.map(function (alias) {
      var name = visualRoomName(alias);
      return {value: alias, text: alias + (name ? "（" + name + "）" : "")};
    }), v.route.start, {value: "", text: "（默认起点）"});
    if (routeStart) {
      if (roomAliases.indexOf(v.route.start) < 0) {
        v.route.start = "";
        routeStart.value = "";
      }
    }
    var goalsInput = byId("visualRouteGoals");
    visualSetControlValue(goalsInput, v.route.goals.join(", "));
    var goalHost = byId("visualRouteGoalList");
    if (goalHost) {
      clear(goalHost);
      if (!roomAliases.length) {
        goalHost.appendChild(el("span", {className: "hint", text: "当前模型无房间。"}));
      } else {
        roomAliases.forEach(function (alias) {
          var checked = v.route.goals.indexOf(alias) >= 0;
          var cb = el("input", {
            type: "checkbox",
            checked: checked,
            attrs: {"aria-label": "目标房间 " + alias}
          });
          cb.addEventListener("change", function () {
            var list = state.visual.route.goals.slice();
            var idx = list.indexOf(alias);
            if (cb.checked && idx < 0) {
              list.push(alias);
            } else if (!cb.checked && idx >= 0) {
              list.splice(idx, 1);
            }
            state.visual.route.goals = list;
            saveVisualPrefs();
            visualSetControlValue(byId("visualRouteGoals"), list.join(", "));
            markVisualDirty("目标房间已变化：点击刷新生成 route 视图。");
          });
          var label = el("label", {className: "checkbox-field"});
          label.appendChild(cb);
          var name = visualRoomName(alias);
          label.appendChild(el("span", {
            text: alias + (name ? "（" + name + "）" : "")
          }));
          goalHost.appendChild(label);
        });
      }
    }
    var closedHost = byId("visualRouteClosedList");
    if (closedHost) {
      clear(closedHost);
      if (!doorIds.length) {
        closedHost.appendChild(el("span", {className: "hint", text: "当前模型无门。"}));
      } else {
        doorIds.forEach(function (did) {
          var spec = visualDoorSpec(did) || {};
          var checked = v.route.closedDoors.indexOf(did) >= 0;
          var cb = el("input", {
            type: "checkbox",
            checked: checked,
            attrs: {"aria-label": "关闭门 " + did}
          });
          cb.addEventListener("change", function () {
            var list = state.visual.route.closedDoors.slice();
            var idx = list.indexOf(did);
            if (cb.checked && idx < 0) {
              list.push(did);
            } else if (!cb.checked && idx >= 0) {
              list.splice(idx, 1);
            }
            state.visual.route.closedDoors = list;
            saveVisualPrefs();
            markVisualDirty("关闭门已变化：点击刷新生成 route 视图。");
          });
          var label = el("label", {className: "checkbox-field"});
          label.appendChild(cb);
          label.appendChild(el("span", {
            text: did + (spec.from || spec.to
              ? "（" + String(spec.from || "?") + " → " + String(spec.to || "?") + "）"
              : "")
          }));
          closedHost.appendChild(label);
        });
      }
    }
    var compareInput = byId("visualCompareText");
    visualSetControlValue(compareInput, v.route.compareText);
    renderRouteGroupControls();

    /* room */
    var roomSelect = byId("visualRoomSelect");
    var roomChoice = v.room.room;
    if (roomAliases.length && roomAliases.indexOf(roomChoice) < 0) {
      roomChoice = roomAliases[0];
      v.room.room = roomChoice;
    }
    fillVisualSelect(roomSelect, roomAliases.map(function (alias) {
      var name = visualRoomName(alias);
      return {value: alias, text: alias + (name ? "（" + name + "）" : "")};
    }), roomChoice, {value: "", text: "（请选择房间）"});
    if (roomSelect && !roomAliases.length) {
      roomSelect.value = "";
    }
    ["x", "y", "w", "h"].forEach(function (key) {
      var node = byId("visualRoomViewport" + key.toUpperCase());
      visualSetControlValue(node, v.room.viewport[key]);
    });
    renderRoomBaseInfo();
    var coord = byId("visualCoordReadout");
    if (coord && !v.room.cursor) {
      coord.textContent = "(x, y) —";
    }

    /* session */
    var npcIds = visualModelNpcs();
    var sessionNpc = v.session.npc;
    if (npcIds.length && npcIds.indexOf(sessionNpc) < 0) {
      sessionNpc = npcIds[0];
      v.session.npc = sessionNpc;
    }
    fillVisualSelect(byId("visualSessionNpc"), npcIds.map(function (nid) {
      var spec = visualNpcSpec(nid) || {};
      var isChoice = typeof spec.prompt === "string" &&
        spec.prompt.indexOf("\\C") >= 0;
      return {value: nid, text: nid + (isChoice ? "（\\C 选择）" : "（纯对话）")};
    }), sessionNpc, {value: "", text: "（请选择 NPC）"});
    fillVisualSelect(byId("visualSessionRoom"), roomAliases.map(function (alias) {
      var name = visualRoomName(alias);
      return {value: alias, text: alias + (name ? "（" + name + "）" : "")};
    }), v.session.room, {value: "", text: "（不指定房间）"});
    if (v.session.room && roomAliases.indexOf(v.session.room) < 0) {
      v.session.room = "";
    }
    renderSessionAnswerState();
    visualSetControlValue(byId("visualSessionLoadCode"), v.session.loadCode);
    renderSessionTraceList();

    /* text */
    fillVisualSelect(byId("visualTextNpc"), npcIds.map(function (nid) {
      return {value: nid, text: nid};
    }), v.text.npc, {value: "", text: "全部 NPC"});
    if (v.text.npc && npcIds.indexOf(v.text.npc) < 0) {
      v.text.npc = "";
    }
    visualSetControlValue(byId("visualTextLanguage"), v.text.language);
    visualSetControlValue(byId("visualTextFont"), v.text.font);
    visualSetControlValue(byId("visualTextLineWidth"), v.text.lineWidth);
    visualSetControlValue(byId("visualTextGlyphChars"), v.text.glyphChars);
    visualSetControlValue(byId("visualTextPreviewField"), v.text.previewField);

    /* diff */
    visualSetControlValue(byId("visualStructuredInput"), v.diff.structuredText);
    visualSetControlValue(byId("visualDiffExpected"), v.diff.expectedText);
    visualSetControlValue(byId("visualDiffStructuredB"), v.diff.structuredBText);
    visualSetControlValue(byId("visualDiffLinks"), v.diff.linksText);

    /* receipt */
    visualSetControlValue(byId("visualStageFilter"), v.receipt.stage);
    renderReceiptControlsSummary();
  }

  function renderRoomBaseInfo() {
    var info = byId("visualRoomBaseInfo");
    if (!info) {
      return;
    }
    var base = state.visual.room.baseMap;
    if (base && base.kind === "inline") {
      info.textContent = "已读取本地 PNG：" + String(base.name || "base_map.png") +
        "（仅内存 base64，不写入磁盘/偏好；点击刷新后由服务端校验并展示）。";
    } else {
      info.textContent = "尚未导入底图：使用原创示意框（schematic）。";
    }
  }

  function renderReceiptControlsSummary() {
    var host = byId("visualReceiptSummary");
    if (!host) {
      return;
    }
    var r = state.visual.receipt;
    if (!r.receipts.length) {
      host.textContent = "尚未选择回执文件（仍可生成全缺失阶段链与补齐建议）。";
      return;
    }
    var names = r.sources.length ? r.sources.join("、") : ("已读取 " + r.receipts.length + " 份回执");
    host.textContent = "已载入回执 " + r.receipts.length + " 份：" + names +
      "（仅本页内存；不读取磁盘备份/游戏文件）。";
  }

  function renderVisualPanel() {
    renderVisualControls();
    var v = state.visual;
    var result = byId("visualResult");
    if (!result) {
      return;
    }
    if (v.dirty) {
      visualDirtyHintText(v.lastView
        ? "输入或模型已变化：当前显示的是上次结果，点击「刷新当前视图」更新。"
        : "选择参数后点击「刷新当前视图」。");
    } else {
      visualDirtyHintText("当前视图为最新只读结果。");
    }
    var rawActive = !!(typeof v.rawRequestText === "string" &&
      v.rawRequestText.trim());
    if (v.lastView && (v.lastKind === v.kind || rawActive)) {
      renderVisualView(v.lastView, {fromCache: true});
    } else if (v.lastView && v.lastView.kind !== v.kind) {
      clear(result);
      result.appendChild(el("p", {
        className: "visual-empty",
        text: "已切换视图类型：点击「刷新当前视图」生成新的 " + v.kind + " 视图。"
      }));
    } else if (!v.lastView) {
      clear(result);
      result.appendChild(el("p", {
        className: "visual-empty",
        text: "尚未生成视图：选择视图类型与参数后点击「刷新当前视图」（只读请求，不写盘）。"
      }));
    }
  }

  /* ------------------------------------------------------------------ *
   * 请求构建（始终发送当前 state.model；不写盘）
   * ------------------------------------------------------------------ */

  function visualRouteOptions() {
    var route = state.visual.route;
    var options = {};
    if (route.goals.length) {
      options.goals = route.goals.slice();
    }
    if (route.closedDoors.length) {
      options.closed_doors = route.closedDoors.slice();
    }
    if (route.collapse.length) {
      options.collapse = route.collapse.slice();
    }
    if (route.start) {
      options.start_room = route.start;
    }
    return options;
  }

  function visualRoomOptions() {
    var room = state.visual.room;
    var vp = room.viewport;
    var pieces = ["x", "y", "w", "h"].map(function (key) {
      return String(vp[key] === null || vp[key] === undefined ? "" : vp[key]).trim();
    });
    var allEmpty = pieces.every(function (piece) {
      return piece === "";
    });
    var options = {};
    if (!allEmpty) {
      if (pieces.some(function (piece) {
        return piece === "";
      })) {
        return {ok: false, error: "视口需要同时填写 x / y / w / h 四个整数（或全部留空使用服务端默认）。"};
      }
      var parsed = pieces.map(function (piece) {
        return visualIntegerText(piece, null);
      });
      if (parsed.some(function (p) {
        return p.empty || !p.valid;
      })) {
        return {ok: false, error: "视口 x / y / w / h 必须是整数（w、h 需 > 0）。"};
      }
      if (parsed[2].value <= 0 || parsed[3].value <= 0) {
        return {ok: false, error: "视口 w / h 必须是正整数。"};
      }
      options.viewport = [
        parsed[0].value, parsed[1].value, parsed[2].value, parsed[3].value
      ];
    }
    options.base_map = room.baseMap && room.baseMap.kind === "inline"
      ? room.baseMap : {kind: "schematic"};
    return {ok: true, options: options};
  }

  function visualTextOptions() {
    var text = state.visual.text;
    var options = {
      language: text.language,
      font: text.font
    };
    if (text.npc) {
      options.npc = text.npc;
    }
    if (text.glyphChars) {
      options.glyph_chars = text.glyphChars;
    }
    var lw = visualIntegerText(text.lineWidth, 1);
    if (!lw.empty) {
      if (!lw.valid) {
        return {ok: false, error: "line_width 必须是正整数或留空。"};
      }
      options.line_width = lw.value;
    }
    return {ok: true, options: options};
  }

  function visualCleanTrace(trace) {
    var out = [];
    (Array.isArray(trace) ? trace : []).forEach(function (event) {
      if (!event || typeof event !== "object") {
        return;
      }
      if (event.event === "trigger") {
        var trigger = {event: "trigger", npc: event.npc};
        if (event.answer !== undefined && event.answer !== null &&
            event.answer !== "") {
          trigger.answer = event.answer;
        }
        out.push(trigger);
      } else if (event.event === "reenter") {
        var reenter = {event: "reenter"};
        if (event.room) {
          reenter.room = event.room;
        }
        out.push(reenter);
      } else if (event.event === "save") {
        out.push({event: "save"});
      } else if (event.event === "load") {
        var load = {event: "load"};
        if (event.code !== undefined && event.code !== null) {
          load.code = event.code;
        }
        out.push(load);
      }
    });
    return out;
  }

  function visualBuildRequest(kind, includeModel) {
    var needsModel = M.visualRequestKindNeedsModel(kind);
    if (needsModel && !state.model) {
      return {ok: false, error: "尚未载入模型：请先打开 YAML 或载入演示示例。"};
    }
    var request = {
      schema: visualRequestSchema(),
      kind: kind
    };
    if (includeModel && needsModel && state.model) {
      request.model = state.model;
    }
    if (kind === "route") {
      var routeOptions = visualRouteOptions();
      if (Object.keys(routeOptions).length) {
        request.options = routeOptions;
      }
      var compareText = state.visual.route.compareText;
      if (typeof compareText === "string" && compareText.trim()) {
        request.defn_text_b = compareText;
      }
      return {ok: true, request: request};
    }
    if (kind === "room") {
      var roomOpts = visualRoomOptions();
      if (!roomOpts.ok) {
        return roomOpts;
      }
      request.options = roomOpts.options;
      return {ok: true, request: request};
    }
    if (kind === "session") {
      request.trace = visualCleanTrace(state.visual.session.trace);
      var traceBText = state.visual.session.traceBText;
      if (typeof traceBText === "string" && traceBText.trim()) {
        var parsedB = visualParseJsonText(traceBText, "候选 B 轨迹");
        if (!parsedB.ok) {
          return {ok: false, error: parsedB.error};
        }
        if (!Array.isArray(parsedB.value)) {
          return {ok: false, error: "候选 B 轨迹必须是事件数组 JSON。"};
        }
        request.trace_b = parsedB.value;
      }
      return {ok: true, request: request};
    }
    if (kind === "text") {
      var textOpts = visualTextOptions();
      if (!textOpts.ok) {
        return textOpts;
      }
      request.options = textOpts.options;
      return {ok: true, request: request};
    }
    if (kind === "diff") {
      var structured = visualParseJsonText(state.visual.diff.structuredText,
        "structured");
      if (structured.empty) {
        return {ok: false, error: "diff 视图需要 structured JSON（请粘贴或选择文件）。"};
      }
      if (!structured.ok) {
        return {ok: false, error: structured.error};
      }
      request.structured = structured.value;
      var expected = visualParseJsonText(state.visual.diff.expectedText,
        "expected");
      if (!expected.empty) {
        if (!expected.ok) {
          return {ok: false, error: expected.error};
        }
        request.expected = expected.value;
      }
      var structuredB = visualParseJsonText(state.visual.diff.structuredBText,
        "structured_b");
      if (!structuredB.empty) {
        if (!structuredB.ok) {
          return {ok: false, error: structuredB.error};
        }
        request.structured_b = structuredB.value;
      }
      var links = visualParseJsonText(state.visual.diff.linksText, "links");
      if (!links.empty) {
        if (!links.ok) {
          return {ok: false, error: links.error};
        }
        if (!Array.isArray(links.value)) {
          return {ok: false, error: "links 必须是 JSON 数组（[{ref, resource}]）。"};
        }
        request.links = links.value;
      }
      return {ok: true, request: request};
    }
    if (kind === "receipt") {
      request.receipts = M.clone(state.visual.receipt.receipts);
      var stage = state.visual.receipt.stage;
      if (stage && stage !== "all") {
        request.options = {stage: stage};
      }
      return {ok: true, request: request};
    }
    return {ok: false, error: "不支持的视图类型：" + String(kind)};
  }

  function visualErrorMessage(err) {
    var msg = err && err.message ? err.message : String(err);
    if (err && err.data && err.data.code &&
        msg.indexOf(String(err.data.code)) < 0) {
      msg += "（" + String(err.data.code) + "）";
    }
    return msg;
  }

  function setVisualStatus(message, kind) {
    var area = byId("visualStatus");
    if (!area) {
      setStatus(message, kind);
      return;
    }
    area.textContent = String(message === null || message === undefined ? "" : message);
    area.className = "visual-status" + (kind ? " " + kind : "");
  }

  function showVisualError(message) {
    setVisualStatus("生成失败：" + String(message), "error");
    var result = byId("visualResult");
    if (result) {
      clear(result);
      var box = el("div", {className: "visual-error-box"});
      box.appendChild(el("strong", {text: "视图生成失败"}));
      box.appendChild(el("p", {text: String(message)}));
      result.appendChild(box);
    }
    var warnings = byId("visualWarnings");
    if (warnings) {
      clear(warnings);
    }
    var perf = byId("visualPerf");
    if (perf) {
      perf.textContent = "未生成（渲染耗时 — ms）";
    }
    visualDirtyHintText("请求失败；请修正输入后点击「刷新当前视图」。");
  }

  function requestVisual() {
    var v = state.visual;
    if (!v) {
      return;
    }
    var rawRequest = typeof v.rawRequestText === "string"
      ? v.rawRequestText.trim() : "";
    var rawMode = !!rawRequest;
    var kind;
    var request;
    if (rawMode) {
      var parsedRaw = visualParseJsonText(rawRequest, "visual 请求");
      if (!parsedRaw.ok) {
        visualSetParseError("visualRequestParseError", parsedRaw.error);
        showVisualError(parsedRaw.error);
        return;
      }
      if (!parsedRaw.value || typeof parsedRaw.value !== "object" ||
          Array.isArray(parsedRaw.value)) {
        var rawShapeError = "visual 请求 JSON 顶层必须是对象（例如 {\"kind\":\"route\",...}）。";
        visualSetParseError("visualRequestParseError", rawShapeError);
        showVisualError(rawShapeError);
        return;
      }
      request = parsedRaw.value;
      kind = request.kind !== undefined && request.kind !== null &&
        String(request.kind) ? String(request.kind)
        : (v.kind || "raw");
      visualSetParseError("visualRequestParseError", "");
    } else {
      kind = v.kind;
      var built = visualBuildRequest(kind, true);
      if (!built.ok) {
        showVisualError(built.error);
        return;
      }
      request = built.request;
    }
    var seq = v.seq + 1;
    v.seq = seq;
    v.busy = true;
    setVisualStatus("正在生成 " + kind + " 视图（只读请求）…", "");
    visualDirtyHintText(rawMode ? "原样请求中…" : "请求中…");
    apiJson("POST", "/api/visual", request).then(function (view) {
      if (seq !== v.seq || (!rawMode && kind !== v.kind)) {
        return;
      }
      if (!view || typeof view !== "object") {
        throw new Error("服务端返回了无效的 visual 视图");
      }
      if (view.ok === false) {
        throw new Error(view.error || "服务端返回失败");
      }
      v.busy = false;
      v.dirty = false;
      v.lastView = view;
      var resolvedKind = String(view.kind || request.kind || kind);
      v.lastKind = resolvedKind;
      var sha = view.input && view.input.sha256
        ? M.visualFormatSha(view.input.sha256, 12) : "—";
      setVisualStatus("已生成 " + resolvedKind + " 视图 · schema " +
        String(view.schema || "deterline.visual/v1") + " · input " + sha +
        " · 只读", "ok");
      renderVisualView(view);
      visualDirtyHintText(rawMode
        ? "当前为原样请求结果（只读、不写盘）。"
        : "当前视图为最新只读结果（不写盘）。");
    }).catch(function (err) {
      if (seq !== v.seq) {
        return;
      }
      v.busy = false;
      showVisualError(visualErrorMessage(err));
    });
  }

  /* ------------------------------------------------------------------ *
   * 可视推演结果通用外壳（状态/警告/图例/a11y/性能）
   * ------------------------------------------------------------------ */

  function renderVisualWarnings(warnings) {
    var host = byId("visualWarnings");
    if (!host) {
      return;
    }
    clear(host);
    (Array.isArray(warnings) ? warnings : []).forEach(function (warning) {
      host.appendChild(el("li", {
        text: "⚠ " + (warning === null || warning === undefined
          ? "" : String(warning))
      }));
    });
  }

  function renderVisualLegend(legend) {
    var host = byId("visualLegend");
    if (!host) {
      return;
    }
    clear(host);
    var items = Array.isArray(legend) ? legend : [];
    if (!items.length) {
      host.appendChild(el("span", {
        className: "visual-legend-item",
        text: "编码约定：文字 + 字形 + 线型/纹理（不只依靠颜色）"
      }));
      return;
    }
    items.forEach(function (item) {
      var box = el("span", {className: "visual-legend-item"});
      if (!item || typeof item !== "object") {
        box.textContent = String(item);
        host.appendChild(box);
        return;
      }
      box.appendChild(el("span", {
        className: "visual-legend-glyph",
        text: item.glyph !== undefined && item.glyph !== null
          ? String(item.glyph) : "•"
      }));
      box.appendChild(el("strong", {
        text: item.label !== undefined && item.label !== null
          ? String(item.label) : String(item.key || "")
      }));
      box.appendChild(el("span", {
        className: "visual-legend-pattern",
        text: "[" + String(item.pattern || "solid") + "]"
      }));
      if (item.text) {
        box.appendChild(el("span", {text: String(item.text)}));
      }
      host.appendChild(box);
    });
  }

  function renderVisualA11y(a11y) {
    var host = byId("visualA11y");
    if (!host) {
      return;
    }
    if (!a11y) {
      host.textContent = "";
      return;
    }
    if (typeof a11y === "string") {
      host.textContent = "无障碍说明：" + a11y;
      return;
    }
    var text = "";
    if (a11y.summary) {
      text += "无障碍摘要：" + String(a11y.summary);
    }
    if (a11y.encoding) {
      text += (text ? " · " : "") + "编码：" + String(a11y.encoding);
    }
    host.textContent = text;
  }

  function visualBundleViewParts(view, data) {
    view = view && typeof view === "object" ? view : {};
    data = data && typeof data === "object" ? data : {};
    var views = Array.isArray(view.views) ? view.views
      : (Array.isArray(data.views) ? data.views : []);
    var commands = Array.isArray(view.commands) ? view.commands
      : (Array.isArray(data.commands) ? data.commands : []);
    var limitations = Array.isArray(view.limitations) ? view.limitations
      : (Array.isArray(data.limitations) ? data.limitations : []);
    var schema = view.schema ? String(view.schema)
      : "deterline.visual-bundle/v1";
    var defSha = view.definition_sha256 !== undefined &&
      view.definition_sha256 !== null
      ? String(view.definition_sha256)
      : (data.definition_sha256 !== undefined &&
          data.definition_sha256 !== null
        ? String(data.definition_sha256) : "");
    if (!defSha && view.input && view.input.defn_sha256) {
      defSha = String(view.input.defn_sha256);
    }
    var title = view.title !== undefined && view.title !== null
      ? String(view.title)
      : (data.title !== undefined && data.title !== null
        ? String(data.title) : "");
    return {
      views: views,
      commands: commands,
      limitations: limitations,
      schema: schema,
      definitionSha: defSha,
      title: title
    };
  }

  function visualCountText(kind, data, view) {
    data = data || {};
    if (kind === "bundle") {
      var bundle = visualBundleViewParts(view || {}, data);
      return "子视图 " + bundle.views.length + " · 命令 " +
        bundle.commands.length + " · 限制 " + bundle.limitations.length;
    }
    if (kind === "route") {
      var rg = data.room_graph || {};
      var tg = data.task_graph || {};
      var rn = Array.isArray(rg.nodes) ? rg.nodes.length : 0;
      var re = Array.isArray(rg.edges) ? rg.edges.length : 0;
      var tn = Array.isArray(tg.states) ? tg.states.length
        : (Array.isArray(tg.nodes) ? tg.nodes.length : 0);
      var te = Array.isArray(tg.transitions) ? tg.transitions.length
        : (Array.isArray(tg.edges) ? tg.edges.length : 0);
      return "房间节点 " + rn + " / 边 " + re + " · 任务节点 " + tn +
        " / 转换 " + te;
    }
    if (kind === "room") {
      var rooms = visualRoomList(data);
      var risks = 0;
      var ents = 0;
      rooms.forEach(function (r) {
        risks += Array.isArray(r.risks) ? r.risks.length : 0;
        ents += visualRoomEntities(r).length;
      });
      return "房间 " + rooms.length + " · 实体 " + ents + " · 风险 " + risks;
    }
    if (kind === "session") {
      var steps = Array.isArray(data.steps) ? data.steps.length : 0;
      return "步骤 " + steps + (data.compare ? " · 含 A/B 对比" : "");
    }
    if (kind === "text") {
      var entries = visualTextEntries(data);
      return "预览字段 " + entries.length;
    }
    if (kind === "diff") {
      var cats = data.categories && typeof data.categories === "object"
        ? Object.keys(data.categories) : [];
      var total = 0;
      cats.forEach(function (cat) {
        var c = data.categories[cat] || {};
        total += Array.isArray(c.items) ? c.items.length : 0;
      });
      return "类别 " + cats.length + " · 条目 " + total;
    }
    if (kind === "receipt") {
      var stages = Array.isArray(data.stages) ? data.stages.length : 0;
      var backups = Array.isArray(data.backup_points)
        ? data.backup_points.length : 0;
      return "阶段 " + stages + " · 备份点 " + backups;
    }
    return "";
  }

  function renderVisualView(view, options) {
    options = options || {};
    var started = visualNow();
    var kind = view && view.kind ? view.kind : "unknown";
    var data = view && view.data && typeof view.data === "object"
      ? view.data : {};
    renderVisualWarnings(view ? view.warnings : []);
    renderVisualLegend(view ? view.legend : []);
    renderVisualA11y(view ? view.a11y : null);
    var result = byId("visualResult");
    if (!result) {
      return;
    }
    clear(result);
    var countText = visualCountText(kind, data, view);
    var heading = el("h2", {
      className: "visual-result-heading",
      text: "可视推演结果 · " + kind +
        (view && view.schema ? "（" + String(view.schema) + "）" : "")
    });
    result.appendChild(heading);
    if (kind === "route") {
      renderRouteView(result, view, data);
    } else if (kind === "bundle") {
      renderBundleView(result, view, data);
    } else if (kind === "room") {
      renderRoomView(result, view, data);
    } else if (kind === "session") {
      renderSessionView(result, view, data);
    } else if (kind === "text") {
      renderTextView(result, view, data);
    } else if (kind === "diff") {
      renderDiffView(result, view, data);
    } else if (kind === "receipt") {
      renderReceiptView(result, view, data);
    } else {
      result.appendChild(el("div", {className: "visual-empty"}));
      result.lastChild.textContent = "不支持的视图类型：" + String(kind);
    }
    var elapsed = visualNow() - started;
    if (elapsed < 0) {
      elapsed = 0;
    }
    state.visual.renderMs = elapsed;
    var perf = byId("visualPerf");
    if (perf) {
      perf.textContent = "渲染耗时 " + elapsed.toFixed(1) + " ms · " +
        (countText || "节点 0");
    }
    if (!options.fromCache) {
      visualDirtyHintText("当前视图为最新只读结果（不写盘）。");
    }
  }

  /* ------------------------------------------------------------------ *
   * 定位定义（从可视推演 ref 跳到「表单」tab 对应字段控件）
   * ------------------------------------------------------------------ */

  function focusDefinitionControl(node, message) {
    if (!node) {
      return false;
    }
    try {
      node.scrollIntoView({block: "center", behavior: "auto"});
    } catch (err) {
      try {
        node.scrollIntoView();
      } catch (err2) {
        /* ignore */
      }
    }
    try {
      node.focus({preventScroll: true});
    } catch (err3) {
      try {
        node.focus();
      } catch (err4) {
        /* ignore */
      }
    }
    var card = node.closest ? node.closest(".editor-card") : null;
    if (card) {
      card.classList.add("visual-highlight");
      setTimeout(function () {
        card.classList.remove("visual-highlight");
      }, 2200);
    }
    setStatus(message || "已定位到表单定义。", "ok");
    return true;
  }

  function visualFindByAttr(attr, value) {
    if (!attr) {
      return null;
    }
    var wanted = value === null || value === undefined ? "" : String(value);
    var nodes = document.querySelectorAll("[" + attr + "]");
    for (var i = 0; i < nodes.length; i += 1) {
      if (nodes[i].getAttribute(attr) === wanted) {
        return nodes[i];
      }
    }
    return null;
  }

  function locateDefinition(ref) {
    var raw = ref === null || ref === undefined ? "" : String(ref).trim();
    if (!raw) {
      return false;
    }
    selectTab("form", false);
    var target = null;
    var message = "已定位定义：" + raw;
    var m;
    if ((m = /^rooms?\.(.+)$/.exec(raw)) || (m = /^room:(.+)$/.exec(raw))) {
      var alias = m[1];
      target = visualFindByAttr("data-focus-key", "room-name:" + alias) ||
        visualFindByAttr("data-path", "rooms." + alias);
    } else if ((m = /^npcs?\.([^.]+)(?:\.(.+))?$/.exec(raw)) ||
        (m = /^npc:([^:]+)(?::(.+))?$/.exec(raw))) {
      var nid = m[1];
      var field = m[2] || "room";
      target = visualFindByAttr("data-focus-key", "npc:" + nid + ":" + field) ||
        visualFindByAttr("data-path", "npcs." + nid + "." + field) ||
        visualFindByAttr("data-focus-key", "npc:" + nid + ":room");
    } else if ((m = /^doors?\.([^.]+)(?:\.(.+))?$/.exec(raw)) ||
        (m = /^door:([^:]+)(?::(.+))?$/.exec(raw))) {
      var did = m[1];
      var dfield = m[2] || "from";
      target = visualFindByAttr("data-focus-key", "door:" + did + ":" + dfield) ||
        visualFindByAttr("data-path", "doors." + did + "." + dfield) ||
        visualFindByAttr("data-focus-key", "door:" + did + ":from");
    } else if ((m = /^states?\.([^.]+)(?:\.(.+))?$/.exec(raw)) ||
        (m = /^state:([^:]+)(?::(.+))?$/.exec(raw))) {
      var sid = m[1];
      var sfield = m[2];
      if (sfield) {
        target = visualFindByAttr("data-focus-key",
          "state:" + sid + ":" + sfield) ||
          visualFindByAttr("data-path", "states." + sid + "." + sfield);
      }
      if (!target) {
        target = visualFindByAttr("data-focus-key", "state:" + sid + ":require") ||
          visualFindByAttr("data-focus-key", "state:" + sid + ":enter-npc") ||
          visualFindByAttr("data-path", "states." + sid + ".code");
      }
    } else if ((m = /^order\[(\d+)\]$/.exec(raw))) {
      var oi = Number(m[1]);
      var section = byId("orderSection");
      if (section && typeof section.scrollIntoView === "function") {
        try {
          section.scrollIntoView({block: "center"});
        } catch (err) {
          section.scrollIntoView();
        }
        var items = section.querySelectorAll("#orderEditor li");
        if (items.length && oi >= 0 && oi < items.length) {
          var li = items[oi];
          if (li) {
            li.setAttribute("tabindex", "-1");
            try {
              li.focus({preventScroll: true});
            } catch (err2) {
              li.focus();
            }
            li.classList.add("visual-highlight");
            setTimeout(function () {
              li.classList.remove("visual-highlight");
            }, 2200);
          }
        }
        setStatus(message, "ok");
        return true;
      }
    }
    if (!target) {
      /* 兼容仅给 id/房间名的引用：尝试匹配房间别名、NPC、门或状态 */
      target = visualFindByAttr("data-focus-key", "room-name:" + raw) ||
        visualFindByAttr("data-focus-key", "npc:" + raw + ":room") ||
        visualFindByAttr("data-focus-key", "door:" + raw + ":from") ||
        visualFindByAttr("data-focus-key", "state:" + raw + ":require");
    }
    if (target) {
      focusDefinitionControl(target, message);
      setStatus(message, "ok");
      return true;
    }
    setStatus("未找到定义控件：" + raw + "（可能在当前模型/版本中不存在）", "warn");
    return false;
  }

  /* ------------------------------------------------------------------ *
   * route 视图：房间图、任务图、分组折叠与图差异
   * ------------------------------------------------------------------ */

  function routeGlyphForNode(node, task) {
    var flags = [];
    if (node.start || node.initial) {
      flags.push("▶");
    }
    if (node.goal) {
      flags.push("★");
    }
    if (node.dead_end) {
      flags.push("■");
    }
    if (node.reachable === false) {
      flags.push("○");
    }
    if (node.synthetic) {
      flags.push("⋯");
    }
    if (node.collapsed) {
      flags.push("▣");
    }
    if (!flags.length) {
      flags.push(task ? "◇" : "□");
    }
    return flags.join(" ");
  }

  function routeGlyphForEdge(edge, task) {
    if (task) {
      if (edge.synthetic || edge.synthetic_chain) {
        return "⋯";
      }
      return edge.guarded ? "→" : "↝";
    }
    if (edge.state === "closed" || edge.closed) {
      return "⊘";
    }
    if (edge.state === "bidirectional" || edge.bidirectional) {
      return "↔";
    }
    return "→";
  }

  function routeEdgeStateLabel(edge, task) {
    if (task) {
      if (edge.synthetic) {
        return "合成链";
      }
      return edge.guarded ? "守卫转换" : "无守卫转换";
    }
    if (edge.state === "closed" || edge.closed) {
      return "关闭";
    }
    if (edge.state === "bidirectional" || edge.bidirectional) {
      return "双向";
    }
    return "单向";
  }

  function normalizeRoomGraph(graph) {
    var out = graph && typeof graph === "object" ? graph : {};
    var nodes = [];
    (Array.isArray(out.nodes) ? out.nodes : []).forEach(function (node) {
      if (!node || typeof node !== "object") {
        return;
      }
      var id = node.id !== undefined && node.id !== null
        ? String(node.id) : (node.alias !== undefined ? String(node.alias) : "");
      if (!id) {
        return;
      }
      nodes.push({
        id: id,
        alias: node.alias !== undefined ? String(node.alias) : id,
        label: node.label !== undefined && node.label !== null
          ? String(node.label) : "",
        ref: node.ref !== undefined && node.ref !== null ? String(node.ref)
          : "rooms." + id,
        start: !!node.start,
        goal: !!node.goal,
        dead_end: !!node.dead_end,
        reachable: node.reachable !== false,
        group: node.group !== undefined && node.group !== null
          ? String(node.group) : "default",
        collapsed: node.collapsed === true
      });
    });
    var edges = [];
    (Array.isArray(out.edges) ? out.edges : []).forEach(function (edge) {
      if (!edge || typeof edge !== "object") {
        return;
      }
      var from = edge.from !== undefined ? String(edge.from) : "";
      var to = edge.to !== undefined ? String(edge.to) : "";
      if (!from || !to) {
        return;
      }
      var state = edge.state !== undefined ? String(edge.state)
        : (edge.closed ? "closed" : "directed");
      edges.push({
        id: edge.id !== undefined ? String(edge.id) : ("edge:" + from + "->" + to),
        ref: edge.ref !== undefined && edge.ref !== null ? String(edge.ref)
          : (edge.door ? "doors." + String(edge.door) : ""),
        door: edge.door !== undefined ? String(edge.door) : "",
        from: from,
        to: to,
        state: state,
        closed: state === "closed" || !!edge.closed,
        bidirectional: state === "bidirectional" || !!edge.bidirectional,
        reachable: edge.reachable !== false
      });
    });
    return {
      nodes: nodes,
      edges: edges,
      groups: Array.isArray(out.groups) ? out.groups : [],
      start: out.start !== undefined ? out.start : null,
      goals: Array.isArray(out.goals) ? out.goals : [],
      closed_doors: Array.isArray(out.closed_doors) ? out.closed_doors : [],
      reachable_rooms: Array.isArray(out.reachable_rooms)
        ? out.reachable_rooms : [],
      unreachable_rooms: Array.isArray(out.unreachable_rooms)
        ? out.unreachable_rooms : [],
      dead_ends: Array.isArray(out.dead_ends) ? out.dead_ends : [],
      raw: out
    };
  }

  function normalizeTaskGraph(graph) {
    var out = graph && typeof graph === "object" ? graph : {};
    var rawNodes = Array.isArray(out.states) ? out.states
      : (Array.isArray(out.nodes) ? out.nodes : []);
    var rawEdges = Array.isArray(out.transitions) ? out.transitions
      : (Array.isArray(out.edges) ? out.edges : []);
    var goals = Array.isArray(out.goals) ? out.goals.map(String) : [];
    var nodes = [];
    var hasWildcard = false;
    rawNodes.forEach(function (node) {
      if (!node || typeof node !== "object") {
        return;
      }
      var id = node.id !== undefined && node.id !== null ? String(node.id)
        : (node.state !== undefined ? String(node.state) : "");
      if (!id) {
        return;
      }
      nodes.push({
        id: id,
        label: node.label !== undefined && node.label !== null
          ? String(node.label) : id,
        ref: node.ref !== undefined && node.ref !== null ? String(node.ref)
          : (node.synthetic ? "" : "states." + id),
        start: !!node.start || !!node.initial,
        goal: !!node.goal || goals.indexOf(id) >= 0,
        dead_end: !!node.dead_end,
        reachable: node.reachable !== false,
        group: node.group !== undefined && node.group !== null
          ? String(node.group) : "default",
        synthetic: !!node.synthetic,
        initial: !!node.initial,
        terminal: !!node.terminal,
        code: node.code !== undefined && node.code !== null ? node.code : null,
        collapsed: node.collapsed === true
      });
    });
    var edges = [];
    rawEdges.forEach(function (edge) {
      if (!edge || typeof edge !== "object") {
        return;
      }
      var from = edge.from !== undefined ? String(edge.from) : "";
      var to = edge.to !== undefined ? String(edge.to) : "";
      if (!from || !to) {
        return;
      }
      if (from === "*") {
        hasWildcard = true;
      }
      edges.push({
        id: edge.id !== undefined ? String(edge.id) : ("transition:" + to),
        ref: edge.ref !== undefined && edge.ref !== null ? String(edge.ref)
          : "states." + to,
        from: from,
        to: to,
        trigger: edge.trigger && typeof edge.trigger === "object"
          ? edge.trigger : null,
        guarded: !!edge.guarded,
        synthetic: !!edge.synthetic,
        synthetic_chain: edge.synthetic === true || String(edge.id || "").indexOf("chain:") === 0
      });
    });
    if (hasWildcard) {
      var exists = nodes.some(function (n) {
        return n.id === "*";
      });
      if (!exists) {
        nodes.push({
          id: "*",
          label: "*（任意态）",
          ref: "",
          start: false,
          goal: false,
          dead_end: false,
          reachable: true,
          group: "default",
          synthetic: true,
          initial: false,
          terminal: false,
          code: null,
          collapsed: false
        });
      }
    }
    return {
      nodes: nodes,
      edges: edges,
      groups: Array.isArray(out.groups) ? out.groups
        : (out.groups && typeof out.groups === "object" ? out.groups : []),
      cross_links: Array.isArray(out.cross_links) ? out.cross_links : [],
      start: out.start !== undefined ? out.start : null,
      goals: goals,
      synthetic: !!out.synthetic,
      dead_ends: Array.isArray(out.dead_ends) ? out.dead_ends : [],
      raw: out
    };
  }

  function edgeTriggerText(trigger) {
    if (!trigger || typeof trigger !== "object") {
      return "";
    }
    if (trigger.door) {
      return "door:" + String(trigger.door);
    }
    if (trigger.npc) {
      return "npc:" + String(trigger.npc) +
        (trigger.answer ? " answer=" + String(trigger.answer) : "");
    }
    return "";
  }

  function routeGraphSvg(graph, options) {
    options = options || {};
    var isTask = !!options.isTask;
    var collapsed = M.visualCollapseNodes(graph.nodes, graph.edges,
      isTask ? null : graph.groups, state.visual.route.collapse);
    var hiddenSet = {};
    collapsed.hiddenNodeIds.forEach(function (id) {
      hiddenSet[id] = true;
    });
    var visibleNodes = graph.nodes.filter(function (node) {
      return !hiddenSet[node.id];
    });
    var visibleEdges = graph.edges.filter(function (edge) {
      return !hiddenSet[edge.from] && !hiddenSet[edge.to] &&
        visibleNodes.some(function (n) { return n.id === edge.from; }) &&
        visibleNodes.some(function (n) { return n.id === edge.to; });
    });
    var wrap = el("div", {className: "visual-svg-scroll"});
    if (!visibleNodes.length) {
      wrap.appendChild(el("p", {
        className: "visual-empty",
        text: "当前折叠状态下没有可显示的节点（取消折叠分组或刷新）。"
      }));
      return {element: wrap, layout: {width: 0, height: 0, nodes: []},
        collapsed: collapsed, visibleNodes: visibleNodes, visibleEdges: visibleEdges};
    }
    var layout = M.visualGraphLayout(visibleNodes, visibleEdges, {
      w: 186,
      h: 62,
      gapX: 46,
      gapY: 42,
      maxCols: 5,
      collapsedGroups: state.visual.route.collapse
    });
    var svgW = Math.max(layout.width, 260);
    var svgH = Math.max(layout.height, 140);
    var uid = "vg" + (++state.visual.activeSvgId);
    var svg = svgEl("svg", {
      "class": "visual-svg",
      width: svgW,
      height: svgH,
      viewBox: "0 0 " + svgW + " " + svgH,
      role: "group",
      "aria-label": options.label || (isTask ? "任务图" : "房间图") +
        "：节点点击或 Enter 定位定义"
    });
    var title = svgEl("title", null, options.title ||
      (isTask ? "任务图（状态机转换）" : "房间图（门与可达性）"));
    svg.appendChild(title);
    var defs = svgEl("defs");
    var marker = svgEl("marker", {
      id: uid + "-arrow",
      viewBox: "0 0 10 10",
      refX: "9",
      refY: "5",
      markerWidth: "7",
      markerHeight: "7",
      orient: "auto-start-reverse",
      markerUnits: "strokeWidth"
    });
    marker.appendChild(svgEl("path", {
      d: "M0 0 L10 5 L0 10 z",
      fill: "#22546b"
    }));
    defs.appendChild(marker);
    svg.appendChild(defs);
    svg.appendChild(svgEl("rect", {
      x: 0, y: 0, width: svgW, height: svgH,
      fill: "#fffdf8", rx: 4
    }));

    var posById = {};
    layout.nodes.forEach(function (box) {
      posById[box.id] = box;
    });

    visibleEdges.forEach(function (edge) {
      var srcBox = posById[edge.from];
      var dstBox = posById[edge.to];
      if (!srcBox || !dstBox) {
        return;
      }
      var line = M.visualEdgeLine(srcBox, dstBox, {curve: 0});
      var glyph = routeGlyphForEdge(edge, isTask);
      var stateText = routeEdgeStateLabel(edge, isTask);
      var edgeClasses = ["visual-edge-group", "visual-edge", edge.state || ""];
      if (!isTask) {
        edgeClasses.push(edge.state);
        if (edge.closed) {
          edgeClasses.push("closed");
        }
      } else {
        if (edge.guarded) {
          edgeClasses.push("guarded");
        }
        if (edge.synthetic_chain) {
          edgeClasses.push("synthetic");
        }
      }
      if (state.visual.highlight && (state.visual.highlight === edge.ref ||
          state.visual.highlight === edge.id)) {
        edgeClasses.push("visual-highlight");
      }
      var g = svgEl("g", {
        "class": edgeClasses.join(" "),
        tabindex: edge.ref ? "0" : "-1",
        role: edge.ref ? "button" : "img",
        "data-edge-ref": edge.ref || "",
        "aria-label": (edge.ref ? "定位 " + edge.ref + "：" : "") +
          edge.from + " " + glyph + " " + edge.to + "（" + stateText + "）"
      });
      g.appendChild(svgEl("title", null,
        (edge.ref || edge.id) + " · " + edge.from + " " + glyph + " " + edge.to +
        " · " + stateText +
        (edge.door ? " · 门 " + edge.door : "") +
        (edge.closed ? " · 关闭（虚线 ⊘）" : "") +
        (isTask && edge.trigger
          ? " · 触发 " + edgeTriggerText(edge.trigger) : "")));
      var hit = svgEl("path", {d: line.path, "class": "visual-edge-hit"});
      var path = svgEl("path", {d: line.path});
      if (!isTask) {
        if (edge.state === "directed" || edge.state === "bidirectional") {
          path.setAttribute("marker-end", "url(#" + uid + "-arrow)");
          if (edge.state === "bidirectional") {
            path.setAttribute("marker-start", "url(#" + uid + "-arrow)");
          }
        }
      } else if (!edge.synthetic_chain) {
        path.setAttribute("marker-end", "url(#" + uid + "-arrow)");
      }
      g.appendChild(hit);
      g.appendChild(path);
      var edgeLabel = glyph + " " + stateText;
      if (!isTask && edge.door) {
        edgeLabel += " · " + visualTruncate(edge.door, 14);
      }
      if (isTask && edge.guarded) {
        edgeLabel += " · require";
      } else if (isTask && !edge.guarded) {
        edgeLabel += " · *";
      }
      if (isTask && edge.trigger) {
        edgeLabel += " · " + visualTruncate(edgeTriggerText(edge.trigger), 18);
      }
      var label = svgEl("text", {
        x: line.labelX,
        y: line.labelY - 6,
        "text-anchor": "middle",
        "class": "visual-edge-label"
      }, visualTruncate(edgeLabel, 30));
      g.appendChild(label);
      function activateEdge(ev) {
        if (ev) {
          ev.stopPropagation();
        }
        if (edge.ref) {
          state.visual.highlight = edge.ref;
          saveVisualPrefs();
        }
        if (edge.ref) {
          locateDefinition(edge.ref);
        } else {
          setVisualStatus("边 " + edge.id + " 无直接定义 ref。", "warn");
        }
      }
      g.addEventListener("click", activateEdge);
      g.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          activateEdge(ev);
        }
      });
      svg.appendChild(g);
    });

    visibleNodes.forEach(function (node) {
      var box = posById[node.id];
      if (!box) {
        return;
      }
      var glyphText = routeGlyphForNode(node, isTask);
      var classes = ["visual-node", "visual-node-group"];
      if (node.start) {
        classes.push("start");
      }
      if (node.goal) {
        classes.push("goal");
      }
      if (node.dead_end || node.terminal) {
        classes.push("dead-end");
      }
      if (node.reachable === false) {
        classes.push("unreachable");
      }
      if (node.group && state.visual.route.collapse.indexOf(node.group) >= 0) {
        classes.push("collapsed");
      }
      if (state.visual.highlight && (state.visual.highlight === node.ref ||
          state.visual.highlight === node.id)) {
        classes.push("visual-highlight");
      }
      var g = svgEl("g", {
        "class": classes.join(" "),
        transform: "translate(" + box.x + "," + box.y + ")",
        tabindex: node.ref ? "0" : "-1",
        role: node.ref ? "button" : "img",
        "data-node-ref": node.ref || "",
        "aria-label": (node.ref ? "定位 " + node.ref + "：" : "") +
          node.label + "（" + node.id + "）" + glyphText
      });
      g.appendChild(svgEl("title", null,
        (node.ref || node.id) + " · " + node.id + " " + node.label +
        " · " + glyphText + " · 组 " + String(node.group || "default")));
      g.appendChild(svgEl("rect", {
        x: 0, y: 0, width: box.w, height: box.h, rx: 8,
        "class": "visual-node-hit"
      }));
      var line1 = node.id + "  " + glyphText;
      g.appendChild(svgEl("text", {
        x: 10, y: 19, "class": "visual-node-glyph"
      }, visualTruncate(line1, 24)));
      var subLabel = isTask
        ? (node.code !== null ? "code " + String(node.code) : node.label)
        : node.label;
      g.appendChild(svgEl("text", {
        x: 10, y: 36, "class": "visual-node-label"
      }, visualTruncate(subLabel, 26)));
      g.appendChild(svgEl("text", {
        x: 10, y: 52, "class": "visual-node-group"
      }, visualTruncate("组 " + String(node.group || "default") +
        (node.terminal ? " · 终态" : "") +
        (node.start || node.initial ? " · 起点 ▶" : "") +
        (node.goal ? " · 目标 ★" : ""), 26)));
      if (node.synthetic && isTask) {
        g.appendChild(el && document.createComment ? document.createComment("synthetic") : document.createComment("synthetic"));
      }
      function activateNode(ev) {
        if (ev) {
          ev.stopPropagation();
        }
        state.visual.highlight = node.ref || node.id;
        saveVisualPrefs();
        if (node.ref) {
          locateDefinition(node.ref);
        } else {
          setVisualStatus("节点 " + node.id + " 为合成占位节点，无直接定义 ref。", "warn");
        }
      }
      g.addEventListener("click", activateNode);
      g.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          activateNode(ev);
        }
      });
      svg.appendChild(g);
    });

    wrap.appendChild(svg);
    return {
      element: wrap,
      layout: layout,
      collapsed: collapsed,
      visibleNodes: visibleNodes,
      visibleEdges: visibleEdges,
      svg: svg
    };
  }

  function appendRouteGraphLists(container, graph, renderResult, isTask) {
    var details = el("details", {className: "visual-graph-list"});
    var visibleNodes = renderResult.visibleNodes || [];
    var visibleEdges = renderResult.visibleEdges || [];
    details.appendChild(el("summary", {
      text: (isTask ? "任务图" : "房间图") + "节点/边列表（" +
        visibleNodes.length + " 节点 / " + visibleEdges.length +
        " 边，可键盘定位定义）"
    }));
    if (!visibleNodes.length && !visibleEdges.length) {
      details.appendChild(el("p", {className: "hint", text: "无可见节点或边。"}));
      container.appendChild(details);
      return;
    }
    var nodeList = el("ul", {className: "visual-node-list"});
    visibleNodes.forEach(function (node) {
      var li = el("li");
      var glyph = routeGlyphForNode(node, isTask);
      var btn = el("button", {
        type: "button",
        className: "visual-ref-button",
        text: glyph + " " + node.id +
          (node.label && node.label !== node.id ? "（" + node.label + "）" : "") +
          " · " + (node.ref || "合成占位")
      });
      btn.addEventListener("click", function () {
        if (node.ref) {
          state.visual.highlight = node.ref;
          saveVisualPrefs();
          locateDefinition(node.ref);
        }
      });
      li.appendChild(btn);
      nodeList.appendChild(li);
    });
    details.appendChild(nodeList);
    var edgeList = el("ul", {className: "visual-edge-list"});
    visibleEdges.forEach(function (edge) {
      var li = el("li");
      var glyph = routeGlyphForEdge(edge, isTask);
      var text = glyph + " " + edge.from + " → " + edge.to + " · " +
        routeEdgeStateLabel(edge, isTask) + (edge.ref ? " · " + edge.ref : "");
      if (edge.ref) {
        var btn = el("button", {
          type: "button",
          className: "visual-ref-button",
          text: text
        });
        btn.addEventListener("click", function () {
          state.visual.highlight = edge.ref;
          saveVisualPrefs();
          locateDefinition(edge.ref);
        });
        li.appendChild(btn);
      } else {
        li.appendChild(el("span", {text: text}));
      }
      edgeList.appendChild(li);
    });
    details.appendChild(el("p", {className: "hint", text: "边："}));
    details.appendChild(edgeList);
    container.appendChild(details);
  }

  function visualGroupMemberList(group) {
    if (Array.isArray(group.members)) {
      return group.members.map(String);
    }
    if (Array.isArray(group.states)) {
      return group.states.map(String);
    }
    if (Array.isArray(group.nodes)) {
      return group.nodes.map(String);
    }
    if (Array.isArray(group.member_refs)) {
      return group.member_refs.map(String);
    }
    return [];
  }

  function visualNormalizeGroupList(groups) {
    var out = [];
    if (Array.isArray(groups)) {
      groups.forEach(function (group) {
        if (typeof group === "string" || typeof group === "number") {
          var sid = String(group);
          if (sid) {
            out.push({
              id: sid,
              label: sid,
              members: [],
              member_refs: [],
              cross_links: [],
              collapsed: false
            });
          }
          return;
        }
        if (!group || typeof group !== "object") {
          return;
        }
        var gid = group.id !== undefined && group.id !== null
          ? String(group.id)
          : (group.label !== undefined && group.label !== null
            ? String(group.label) : "");
        if (!gid) {
          return;
        }
        out.push({
          id: gid,
          label: group.label !== undefined && group.label !== null
            ? String(group.label) : gid,
          members: visualGroupMemberList(group),
          member_refs: Array.isArray(group.member_refs)
            ? group.member_refs.map(String) : [],
          cross_links: Array.isArray(group.cross_links)
            ? group.cross_links.slice() : [],
          collapsed: group.collapsed === true
        });
      });
    } else if (groups && typeof groups === "object") {
      Object.keys(groups).forEach(function (key) {
        var raw = groups[key] && typeof groups[key] === "object"
          ? groups[key] : {};
        var gid = raw.id !== undefined && raw.id !== null
          ? String(raw.id) : String(key);
        out.push({
          id: gid,
          label: raw.label !== undefined && raw.label !== null
            ? String(raw.label) : gid,
          members: visualGroupMemberList(raw),
          member_refs: Array.isArray(raw.member_refs)
            ? raw.member_refs.map(String) : [],
          cross_links: Array.isArray(raw.cross_links)
            ? raw.cross_links.slice() : [],
          collapsed: raw.collapsed === true
        });
      });
    }
    return out;
  }

  function routeGroupCrossLinks(group, roomGraph, collapsed) {
    var links = Array.isArray(group.cross_links) ? group.cross_links.slice()
      : [];
    if (links.length) {
      return links;
    }
    var gid = group.id !== undefined ? String(group.id) : "";
    var nodeGroup = {};
    roomGraph.nodes.forEach(function (node) {
      if (node.group) {
        nodeGroup[node.id] = node.group;
      }
    });
    var groupMembers = {};
    (Array.isArray(group.members) ? group.members : []).forEach(function (m) {
      groupMembers[String(m)] = true;
    });
    var out = [];
    roomGraph.edges.forEach(function (edge) {
      if (nodeGroup[edge.from] !== gid && nodeGroup[edge.to] !== gid) {
        return;
      }
      var fromG = nodeGroup[edge.from] || "default";
      var toG = nodeGroup[edge.to] || "default";
      if (fromG === gid && toG === gid) {
        return;
      }
      if (!groupMembers[edge.from] && !groupMembers[edge.to] &&
          fromG !== gid && toG !== gid) {
        return;
      }
      out.push({
        id: edge.id,
        ref: edge.ref,
        from: edge.from,
        to: edge.to,
        from_group: fromG,
        to_group: toG,
        state: edge.state,
        reachable: edge.reachable
      });
    });
    return out;
  }

  function renderRouteGroupsBlock(container, roomGraph, taskGraph) {
    var groups = roomGraph.groups.slice();
    if (!groups.length) {
      var seen = {};
      roomGraph.nodes.forEach(function (node) {
        var gid = node.group || "default";
        if (seen[gid]) {
          return;
        }
        seen[gid] = true;
        groups.push({
          id: gid,
          label: gid,
          members: roomGraph.nodes.filter(function (n) {
            return (n.group || "default") === gid;
          }).map(function (n) { return n.id; }),
          collapsed: state.visual.route.collapse.indexOf(gid) >= 0,
          cross_links: []
        });
      });
    }
    var card = el("div", {className: "visual-subcard"});
    card.appendChild(el("h3", {text: "分组与跨组边（折叠后仍显示跨组边，D03.04）"}));
    if (!groups.length) {
      card.appendChild(el("p", {className: "hint", text: "当前图没有分组信息。"}));
    }
    var collapsedResult = M.visualCollapseNodes(
      roomGraph.nodes, roomGraph.edges, roomGraph.groups,
      state.visual.route.collapse);
    card.appendChild(el("p", {
      className: "hint",
      text: "已折叠分组 " + (state.visual.route.collapse.length
        ? state.visual.route.collapse.join("、") : "（无）") +
        "；本地隐藏节点 " + collapsedResult.hiddenNodeIds.length +
        " 个；保留跨组边 " + collapsedResult.crossEdgeCount + " 条（✦ 不因折叠丢失）。"
    }));
    groups.forEach(function (group) {
      var gid = group.id !== undefined ? String(group.id)
        : String(group.label || "default");
      var isCollapsed = state.visual.route.collapse.indexOf(gid) >= 0;
      var cross = routeGroupCrossLinks(group, roomGraph, collapsedResult);
      var box = el("div", {className: "visual-collapsed-group"});
      box.appendChild(el("h4", {
        text: "▣ 分组 " + gid + " · " + (Array.isArray(group.members)
          ? group.members.length : 0) + " 个房间 · " +
          (isCollapsed ? "已折叠（隐藏节点）" : "展开")
      }));
      var members = Array.isArray(group.members) ? group.members : [];
      if (members.length) {
        var ul = el("ul", {className: "visual-inline-list"});
        members.forEach(function (member) {
          var li = el("li");
          var btn = el("button", {
            type: "button",
            className: "visual-ref-button",
            text: String(member)
          });
          btn.addEventListener("click", function () {
            locateDefinition("rooms." + String(member));
          });
          li.appendChild(btn);
          ul.appendChild(li);
        });
        box.appendChild(el("p", {
          className: "hint",
          text: "成员房间（点击定位定义）："
        }));
        box.appendChild(ul);
      }
      box.appendChild(el("p", {
        className: "hint",
        text: "跨组边 " + cross.length + " 条（外部引用保留）"
      }));
      if (cross.length) {
        var list = el("ul", {className: "visual-edge-list"});
        cross.forEach(function (link) {
          var li = el("li");
          var glyph = link.state === "closed" ? "⊘"
            : (link.state === "bidirectional" ? "↔" : "→");
          var text = glyph + " " + String(link.from) + " → " +
            String(link.to) + " · " + String(link.state || "") +
            " [" + String(link.from_group || "?") + " ⇢ " +
            String(link.to_group || "?") + "]";
          if (link.ref) {
            var btn = el("button", {
              type: "button",
              className: "visual-ref-button",
              text: text
            });
            btn.addEventListener("click", function () {
              state.visual.highlight = link.ref;
              saveVisualPrefs();
              locateDefinition(link.ref);
            });
            li.appendChild(btn);
          } else {
            li.appendChild(el("span", {text: text}));
          }
          list.appendChild(li);
        });
        box.appendChild(list);
      } else {
        box.appendChild(el("p", {className: "hint", text: "无跨组边。"}));
      }
      card.appendChild(box);
    });
    if (taskGraph) {
      var taskGroupList = visualNormalizeGroupList(taskGraph.groups);
      var taskCrossLinks = Array.isArray(taskGraph.cross_links)
        ? taskGraph.cross_links.slice() : [];
      var taskGroups = {};
      taskGraph.nodes.forEach(function (node) {
        var gid = node.group || "default";
        taskGroups[gid] = (taskGroups[gid] || 0) + 1;
      });
      var gidList = Object.keys(taskGroups).sort();
      function appendTaskLinks(host, links, emptyText) {
        if (!links.length) {
          if (emptyText) {
            host.appendChild(el("p", {className: "hint", text: emptyText}));
          }
          return;
        }
        var list = el("ul", {className: "visual-edge-list"});
        links.forEach(function (link) {
          var li = el("li");
          if (!link || typeof link !== "object") {
            li.appendChild(el("span", {
              text: link === null || link === undefined ? "" : String(link)
            }));
            list.appendChild(li);
            return;
          }
          var glyph = link.synthetic ? "⋯"
            : (link.guarded ? "→" : "↝");
          var fromText = link.from !== undefined && link.from !== null
            ? link.from
            : (link.from_state !== undefined && link.from_state !== null
              ? link.from_state
              : (link.from_ref !== undefined && link.from_ref !== null
                ? link.from_ref : "?"));
          var toText = link.to !== undefined && link.to !== null
            ? link.to
            : (link.to_state !== undefined && link.to_state !== null
              ? link.to_state
              : (link.to_ref !== undefined && link.to_ref !== null
                ? link.to_ref : "?"));
          var text = glyph + " " + String(fromText) + " → " +
            String(toText) +
            (link.id !== undefined && link.id !== null
              ? " · " + String(link.id) : "") +
            (link.from_group !== undefined && link.from_group !== null
              ? " [" + String(link.from_group) + " ⇢ " +
                String(link.to_group !== undefined && link.to_group !== null
                  ? link.to_group : "?") + "]"
              : "");
          if (link.ref) {
            var btn = el("button", {
              type: "button",
              className: "visual-ref-button",
              text: text + " · " + String(link.ref)
            });
            btn.addEventListener("click", function () {
              state.visual.highlight = String(link.ref);
              saveVisualPrefs();
              locateDefinition(link.ref);
            });
            li.appendChild(btn);
          } else {
            li.appendChild(el("span", {text: text}));
          }
          list.appendChild(li);
        });
        host.appendChild(list);
      }
      if (taskGroupList.length || taskCrossLinks.length || gidList.length) {
        var taskBox = el("div", {
          className: "visual-collapsed-group visual-task-groups"
        });
        taskBox.appendChild(el("h4", {
          text: "任务图分组与跨组边（分组 " + taskGroupList.length +
            " · cross_links " + taskCrossLinks.length + "）"
        }));
        if (taskGroupList.length) {
          taskGroupList.forEach(function (group) {
            var gid = group.id;
            var isCollapsed = state.visual.route.collapse.indexOf(gid) >= 0;
            var groupBox = el("div", {className: "visual-collapsed-group"});
            var members = group.members.length ? group.members
              : group.member_refs;
            groupBox.appendChild(el("h5", {
              text: "▣ 任务分组 " + gid + " · " + members.length +
                " 个状态 · " +
                (isCollapsed ? "已折叠（隐藏节点）" : "展开")
            }));
            if (members.length) {
              var memberList = el("ul", {className: "visual-inline-list"});
              members.forEach(function (member) {
                var memberText = String(member);
                var memberRef = memberText.indexOf(".") >= 0 ||
                  memberText.indexOf(":") >= 0
                  ? memberText : "states." + memberText;
                var memberLi = el("li");
                var memberBtn = el("button", {
                  type: "button",
                  className: "visual-ref-button",
                  text: memberText
                });
                memberBtn.addEventListener("click", function () {
                  locateDefinition(memberRef);
                });
                memberLi.appendChild(memberBtn);
                memberList.appendChild(memberLi);
              });
              groupBox.appendChild(memberList);
            }
            var groupLinks = Array.isArray(group.cross_links)
              ? group.cross_links : [];
            if (groupLinks.length) {
              groupBox.appendChild(el("p", {
                className: "hint",
                text: "跨组边 " + groupLinks.length + " 条（外部引用保留）"
              }));
              appendTaskLinks(groupBox, groupLinks, "");
            }
            taskBox.appendChild(groupBox);
          });
        } else if (gidList.length) {
          taskBox.appendChild(el("p", {
            className: "hint",
            text: "任务图分组：" + gidList.map(function (gid) {
              return "▣ " + gid + "（" + taskGroups[gid] + " 状态）";
            }).join(" · ")
          }));
        }
        if (taskCrossLinks.length) {
          taskBox.appendChild(el("p", {
            className: "hint",
            text: "任务图 cross_links（" + taskCrossLinks.length +
              " 条，后端保留显示）："
          }));
          appendTaskLinks(taskBox, taskCrossLinks, "");
        }
        card.appendChild(taskBox);
      }
    }
    container.appendChild(card);
  }

  function renderGraphDiffBlock(container, diff) {
    if (!diff || typeof diff !== "object") {
      return;
    }
    var card = el("div", {className: "visual-subcard"});
    card.appendChild(el("h3", {text: "图差异（A 当前模型 ↔ B 候选）"}));
    var counts = diff.counts && typeof diff.counts === "object"
      ? diff.counts : {};
    card.appendChild(el("p", {
      className: "visual-summary-line",
      text: "新增节点 " + (counts.added_nodes !== undefined
        ? counts.added_nodes : (diff.added_nodes || []).length) +
        " · 移除节点 " + (counts.removed_nodes !== undefined
          ? counts.removed_nodes : (diff.removed_nodes || []).length) +
        " · 改动节点 " + (counts.changed_nodes !== undefined
          ? counts.changed_nodes : (diff.changed_nodes || []).length) +
        " · 新增边 " + (counts.added_edges !== undefined
          ? counts.added_edges : (diff.added_edges || []).length) +
        " · 移除边 " + (counts.removed_edges !== undefined
          ? counts.removed_edges : (diff.removed_edges || []).length) +
        " · 改动边 " + (counts.changed_edges !== undefined
          ? counts.changed_edges : (diff.changed_edges || []).length)
    }));
    function renderDiffList(title, items, glyph, action) {
      var box = el("div", {className: "visual-diff-group"});
      box.appendChild(el("h4", {
        text: glyph + " " + title + "（" + (items || []).length + "）"
      }));
      if (!items || !items.length) {
        box.appendChild(el("p", {className: "hint", text: "无。"}));
        return box;
      }
      var ul = el("ul", {className: "visual-node-list"});
      items.forEach(function (item) {
        if (!item || typeof item !== "object") {
          return;
        }
        var li = el("li");
        var text = glyph + " " + String(item.kind || action) + " · " +
          String(item.id || "") + (item.from || item.to
            ? " · " + String(item.from || "?") + " → " + String(item.to || "?")
            : "");
        if (item.ref) {
          var btn = el("button", {
            type: "button",
            className: "visual-ref-button",
            text: text + " · " + String(item.ref)
          });
          btn.addEventListener("click", function () {
            state.visual.highlight = String(item.ref);
            saveVisualPrefs();
            locateDefinition(item.ref);
          });
          li.appendChild(btn);
        } else {
          li.appendChild(el("span", {text: text}));
        }
        if (item.detail && typeof item.detail === "object") {
          var detailText = Object.keys(item.detail).map(function (field) {
            var entry = item.detail[field];
            if (entry && typeof entry === "object" &&
                Object.prototype.hasOwnProperty.call(entry, "a")) {
              return field + ": " + visualSummarizeValue(entry.a, 40) +
                " → " + visualSummarizeValue(entry.b, 40);
            }
            return field + ": " + visualSummarizeValue(entry, 40);
          }).join("； ");
          li.appendChild(el("span", {
            className: "hint",
            text: " " + visualTruncate(detailText, 180)
          }));
        }
        ul.appendChild(li);
      });
      box.appendChild(ul);
      return box;
    }
    card.appendChild(renderDiffList("新增节点", diff.added_nodes, "＋", "added"));
    card.appendChild(renderDiffList("移除节点", diff.removed_nodes, "－", "removed"));
    card.appendChild(renderDiffList("改动节点", diff.changed_nodes, "≠", "changed"));
    card.appendChild(renderDiffList("新增边", diff.added_edges, "＋", "added"));
    card.appendChild(renderDiffList("移除边", diff.removed_edges, "－", "removed"));
    card.appendChild(renderDiffList("改动边", diff.changed_edges, "≠", "changed"));
    container.appendChild(card);
  }

  function renderRouteView(container, view, data) {
    var roomGraph = normalizeRoomGraph(data.room_graph);
    var taskGraph = normalizeTaskGraph(data.task_graph);
    var summary = "patch_id " + String(data.patch_id || "—") +
      " · 起点 " + String(roomGraph.start || "—") +
      " · 目标 " + (roomGraph.goals.length ? roomGraph.goals.join("、") : "—") +
      " · 可达 " + roomGraph.reachable_rooms.length +
      " · 不可达 " + roomGraph.unreachable_rooms.length +
      " · 死路 " + roomGraph.dead_ends.length +
      (taskGraph.synthetic ? " · 任务图 synthetic ⋯" : "");
    container.appendChild(el("p", {className: "visual-summary-line", text: summary}));
    if (roomGraph.unreachable_rooms.length || roomGraph.dead_ends.length) {
      var flagLine = el("p", {className: "visual-summary-line"});
      if (roomGraph.unreachable_rooms.length) {
        flagLine.appendChild(el("span", {
          text: "○ 不可达房间：" + roomGraph.unreachable_rooms.join("、") + "　"
        }));
      }
      if (roomGraph.dead_ends.length) {
        flagLine.appendChild(el("span", {
          text: "■ 死路：" + roomGraph.dead_ends.map(function (d) {
            return String(d.id || d.room || d.ref || "");
          }).join("、")
        }));
      }
      container.appendChild(flagLine);
    }

    var roomCard = el("div", {className: "visual-subcard"});
    roomCard.appendChild(el("h3", {text: "房间图（room_graph）"}));
    roomCard.appendChild(el("p", {
      className: "hint",
      text: "节点：▶ 起点 · ★ 目标 · ■ 死路 · ○ 不可达 · ▣ 折叠；边：→ 单向 · ↔ 双向 · ⊘ 关闭（虚线）。点击或 Tab+Enter 定位定义。"
    }));
    var roomRender = routeGraphSvg(roomGraph, {
      isTask: false,
      label: "房间图：节点与边可点击定位定义",
      title: "房间图（房间节点 + 门边；起点/目标/死路/可达编码）"
    });
    roomCard.appendChild(roomRender.element);
    appendRouteGraphLists(roomCard, roomGraph, roomRender, false);
    container.appendChild(roomCard);

    var taskCard = el("div", {className: "visual-subcard"});
    taskCard.appendChild(el("h3", {
      text: "任务图（task_graph）" + (taskGraph.synthetic
        ? " · synthetic ⋯ 占位链" : "")
    }));
    taskCard.appendChild(el("p", {
      className: "hint",
      text: taskGraph.synthetic
        ? "定义未声明 states：任务图为按 order 合成的线性占位链（synthetic），不代表真实状态机语义。"
        : "状态节点：▶ initial · ★ 目标/终态 · ■ 死路 · ○ 不可达；转换边：→ 守卫/无守卫，⋯ 合成链；* 为任意态伪节点。"
    }));
    var taskRender = routeGraphSvg(taskGraph, {
      isTask: true,
      label: "任务图：状态与转换可点击定位定义",
      title: "任务图（状态机状态与转换）"
    });
    taskCard.appendChild(taskRender.element);
    appendRouteGraphLists(taskCard, taskGraph, taskRender, true);
    container.appendChild(taskCard);

    renderRouteGroupsBlock(container, roomGraph, taskGraph);
    if (data.graph_diff) {
      renderGraphDiffBlock(container, data.graph_diff);
    }
    if (data.defn_sha256_b) {
      container.appendChild(el("p", {
        className: "hint",
        text: "候选 B 定义 sha256：" + String(data.defn_sha256_b) +
          "（差值仅静态推演）"
      }));
    }
    renderRouteGroupControls();
  }

  /* ------------------------------------------------------------------ *
   * room 视图：几何示意、实体量测、风险
   * ------------------------------------------------------------------ */

  function visualRoomList(data) {
    var out = [];
    if (!data || typeof data !== "object") {
      return out;
    }
    var raw = data.rooms;
    var order = Array.isArray(data.room_order) ? data.room_order : [];
    var seen = {};
    function add(alias, room) {
      if (!room || typeof room !== "object") {
        return;
      }
      var id = room.alias !== undefined ? String(room.alias)
        : (room.id !== undefined ? String(room.id) : String(alias || ""));
      if (!id || seen[id]) {
        return;
      }
      seen[id] = true;
      var copy = M.clone(room);
      if (!copy.alias) {
        copy.alias = id;
      }
      if (!copy.id) {
        copy.id = id;
      }
      out.push(copy);
    }
    if (Array.isArray(raw)) {
      raw.forEach(function (room, idx) {
        if (room && typeof room === "object") {
          add(room.alias || room.id || ("room" + idx), room);
        }
      });
    } else if (raw && typeof raw === "object") {
      var keys = order.length ? order.slice() : Object.keys(raw);
      keys.forEach(function (alias) {
        if (Object.prototype.hasOwnProperty.call(raw, alias)) {
          add(alias, raw[alias]);
        }
      });
      Object.keys(raw).forEach(function (alias) {
        if (!Object.prototype.hasOwnProperty.call(seen, alias)) {
          add(alias, raw[alias]);
        }
      });
    }
    return out;
  }

  function visualRoomEntities(room) {
    var out = [];
    if (!room || typeof room !== "object") {
      return out;
    }
    var entities = room.entities;
    function addEntity(entity, fallbackKind, fallbackId) {
      if (!entity || typeof entity !== "object") {
        return;
      }
      var kind = entity.kind !== undefined ? String(entity.kind)
        : String(fallbackKind || "npc");
      var id = entity.id !== undefined && entity.id !== null
        ? String(entity.id) : String(fallbackId || "");
      if (!id) {
        return;
      }
      var copy = M.clone(entity);
      copy.kind = kind;
      copy.id = id;
      copy.ref = entity.ref !== undefined && entity.ref !== null
        ? String(entity.ref)
        : ((kind === "door" ? "doors." : "npcs.") + id);
      copy.x = visualNumber(entity.x);
      copy.y = visualNumber(entity.y);
      if (copy.x === null) {
        copy.x = 0;
      }
      if (copy.y === null) {
        copy.y = 0;
      }
      var rng = visualNumber(
        kind === "npc"
          ? (entity.range !== undefined ? entity.range : 60)
          : (entity.door_radius !== undefined ? entity.door_radius : 80));
      if (rng === null || rng < 0) {
        rng = kind === "door" ? 80 : 60;
      }
      copy.range = rng;
      if (!Array.isArray(copy.trigger_box) || copy.trigger_box.length !== 4) {
        copy.trigger_box = [
          copy.x - rng, copy.y - rng, copy.x + rng, copy.y + rng
        ];
      }
      out.push(copy);
    }
    if (Array.isArray(entities)) {
      entities.forEach(function (entity, index) {
        addEntity(entity, entity && entity.kind ? entity.kind : "npc",
          "entity" + index);
      });
    } else if (entities && typeof entities === "object") {
      ["npcs", "doors"].forEach(function (key) {
        var kind = key === "doors" ? "door" : "npc";
        var group = entities[key];
        if (Array.isArray(group)) {
          group.forEach(function (entity, index) {
            addEntity(entity, kind, kind + index);
          });
        } else if (group && typeof group === "object") {
          Object.keys(group).forEach(function (id) {
            addEntity(group[id], kind, id);
          });
        }
      });
      /* 兼容扁平实体数组/映射 */
      if (!out.length) {
        Object.keys(entities).forEach(function (key) {
          if (key === "npcs" || key === "doors") {
            return;
          }
          var value = entities[key];
          if (value && typeof value === "object") {
            addEntity(value, value.kind || (key.indexOf("door") >= 0 ? "door" : "npc"), key);
          }
        });
      }
    }
    return out;
  }

  function roomOrderIndexMap(room) {
    var map = {};
    var order = room && Array.isArray(room.order) ? room.order : [];
    order.forEach(function (entry, idx) {
      if (!entry || typeof entry !== "object") {
        return;
      }
      var itemRef = entry.item_ref !== undefined ? String(entry.item_ref)
        : (entry.ref !== undefined ? String(entry.ref) : "");
      if (itemRef) {
        map[itemRef] = entry.index !== undefined ? Number(entry.index) : idx;
      }
      if (entry.kind && entry.id) {
        map[(entry.kind === "door" ? "doors." : "npcs.") +
          String(entry.id)] = entry.index !== undefined
          ? Number(entry.index) : idx;
      }
    });
    return map;
  }

  function validRoomBaseMap(room, data) {
    var base = room && room.base_map;
    if (!base || typeof base !== "object" || base.kind !== "inline" ||
        base.mime !== "image/png") {
      return null;
    }
    var spec = base;
    if (base.ref && data && data.base_maps && typeof data.base_maps === "object") {
      var shared = data.base_maps[String(base.ref)];
      if (shared && typeof shared === "object" &&
          shared.kind === "inline" && shared.mime === "image/png") {
        spec = shared;
      }
    }
    var encoded = spec.data_base64;
    if (typeof encoded !== "string" || !/^[A-Za-z0-9+/=]+$/.test(encoded)) {
      return null;
    }
    return {
      kind: "inline",
      mime: "image/png",
      name: base.name || spec.name || "base_map.png",
      sha256: base.sha256 || spec.sha256 || "",
      size_bytes: base.size_bytes !== undefined ? base.size_bytes : spec.size_bytes,
      data_base64: encoded,
      ref: base.ref || null
    };
  }

  function svgWorldPoint(svg, w, h, clientX, clientY) {
    try {
      if (typeof svg.createSVGPoint === "function" &&
          typeof svg.getScreenCTM === "function") {
        var ctm = svg.getScreenCTM();
        if (ctm) {
          var pt = svg.createSVGPoint();
          pt.x = clientX;
          pt.y = clientY;
          var local = pt.matrixTransform(ctm.inverse());
          return {
            x: Math.max(0, Math.min(w, Math.round(local.x))),
            y: Math.max(0, Math.min(h, Math.round(local.y)))
          };
        }
      }
    } catch (err) {
      /* fallback 下方矩形映射 */
    }
    var rect = svg.getBoundingClientRect();
    var rx = rect.width > 0 ? (clientX - rect.left) / rect.width : 0;
    var ry = rect.height > 0 ? (clientY - rect.top) / rect.height : 0;
    return {
      x: Math.max(0, Math.min(w, Math.round(rx * w))),
      y: Math.max(0, Math.min(h, Math.round(ry * h)))
    };
  }

  function renderRoomBaseInfoFromView(room, data) {
    var base = validRoomBaseMap(room, data);
    var info = byId("visualRoomBaseInfo");
    if (info) {
      if (base) {
        info.textContent = "底图：inline PNG · " + String(base.name || "base_map.png") +
          " · sha256 " + (base.sha256 ? M.visualFormatSha(base.sha256, 12) : "—") +
          " · " + String(base.size_bytes !== undefined ? base.size_bytes : "?") +
          " 字节（服务端已校验，仅内存示意）。";
      } else if (room && room.base_map && room.base_map.kind === "inline") {
        info.textContent = "服务端返回的底图未通过前端安全校验（mime/base64），改为原创示意框。";
      } else {
        info.textContent = "原创示意框（schematic）：" +
          String(room && room.base_map && room.base_map.label
            ? room.base_map.label : "无真实背景图；仅作布局示意。");
      }
    }
  }

  function renderRoomBaseMapImage(room, stage, w, h, data) {
    var base = validRoomBaseMap(room, data);
    if (!base) {
      return false;
    }
    var img = el("img", {
      className: "visual-room-base-map",
      attrs: {
        src: "data:image/png;base64," + base.data_base64,
        alt: "底图 " + String(base.name || "base_map.png") +
          "（仅内存示意，非游戏文件）",
        width: String(w),
        height: String(h)
      }
    });
    stage.appendChild(img);
    return true;
  }

  function visualRoomViewport(room, w, h) {
    return Array.isArray(room && room.viewport) && room.viewport.length === 4
      ? room.viewport.map(function (v) { return visualNumber(v) || 0; })
      : [0, 0, w, Math.min(h, 240)];
  }

  function visualViewOrigin(viewport) {
    if (!Array.isArray(viewport) || viewport.length < 2) {
      return {x: 0, y: 0};
    }
    var vx = visualNumber(viewport[0]);
    var vy = visualNumber(viewport[1]);
    return {
      x: vx === null ? 0 : vx,
      y: vy === null ? 0 : vy
    };
  }

  function visualViewCoordText(x, y, viewport) {
    var origin = visualViewOrigin(viewport);
    var wx = visualNumber(x);
    var wy = visualNumber(y);
    if (wx === null) {
      wx = 0;
    }
    if (wy === null) {
      wy = 0;
    }
    return "view=(" + (wx - origin.x) + ", " + (wy - origin.y) + ")";
  }

  function visualCameraReferenceText(value, preferredKeys) {
    if (value === null || value === undefined) {
      return "";
    }
    if (typeof value === "string") {
      return value.trim();
    }
    if (typeof value !== "object") {
      return String(value);
    }
    var parts = [];
    var keys = Array.isArray(preferredKeys) && preferredKeys.length
      ? preferredKeys : ["relation", "formula", "note"];
    keys.forEach(function (key) {
      var raw = value[key];
      if (raw === undefined || raw === null) {
        return;
      }
      var text = typeof raw === "object"
        ? visualSummarizeValue(raw, 200) : String(raw);
      if (text && text !== "—") {
        parts.push(key + "=" + text);
      }
    });
    if (!parts.length) {
      Object.keys(value).forEach(function (key) {
        var raw = value[key];
        if (raw === undefined || raw === null) {
          return;
        }
        var text = typeof raw === "object"
          ? visualSummarizeValue(raw, 120) : String(raw);
        if (text && text !== "—") {
          parts.push(key + "=" + text);
        }
      });
    }
    return parts.join(" · ");
  }

  function renderRoomView(container, view, data) {
    var rooms = visualRoomList(data);
    if (!rooms.length) {
      container.appendChild(el("div", {
        className: "visual-empty",
        text: "room 视图没有返回房间数据。"
      }));
      return;
    }
    var aliases = rooms.map(function (r) {
      return String(r.alias || r.id);
    });
    var selected = state.visual.room.room;
    if (!selected || aliases.indexOf(selected) < 0) {
      selected = aliases[0];
      state.visual.room.room = selected;
    }
    var room = rooms.filter(function (r) {
      return String(r.alias || r.id) === selected;
    })[0] || rooms[0];
    var alias = String(room.alias || room.id || selected);
    state.visual.room.lastAlias = alias;
    state.visual.room.selectedEntity = null;
    if (state.visual.room.room !== alias) {
      state.visual.room.room = alias;
    }
    var roomSelect = byId("visualRoomSelect");
    if (roomSelect) {
      visualSetControlValue(byId("visualRoomSelect"), alias);
    }
    var size = Array.isArray(room.size) && room.size.length >= 2
      ? [Math.max(1, visualNumber(room.size[0]) || 1),
        Math.max(1, visualNumber(room.size[1]) || 1)]
      : [320, 240];
    var w = size[0];
    var h = size[1];
    var viewport = visualRoomViewport(room, w, h);
    var vpW = viewport[2] > 0 ? viewport[2] : w;
    var vpH = viewport[3] > 0 ? viewport[3] : h;
    var scrollMode = room.scroll_mode ? String(room.scroll_mode)
      : (h > vpH ? "vertical-scroll" : "static");
    var scrollBounds = room.scroll_bounds && typeof room.scroll_bounds === "object"
      ? room.scroll_bounds : {min_y: 0, max_y: scrollMode === "vertical-scroll"
        ? Math.max(0, h - vpH) : 0};
    var entities = visualRoomEntities(room);
    var orderMap = roomOrderIndexMap(room);
    var risks = Array.isArray(room.risks) ? room.risks : [];
    var riskRefs = {};
    risks.forEach(function (risk) {
      (Array.isArray(risk.refs) ? risk.refs : []).forEach(function (ref) {
        riskRefs[String(ref)] = true;
      });
    });

    var summaryLine = "patch_id " + String(data.patch_id || "—") +
      " · 房间 " + alias + (room.label ? "（" + String(room.label) + "）" : "") +
      " · 尺寸 " + w + "×" + h + "（尺寸来源 " +
      String(room.size_source || "—") + "）" +
      " · 滚动模式 " + scrollMode +
      " · 视口 [" + viewport.join(", ") + "]" +
      " · 实体 " + entities.length +
      " · 风险 " + risks.length;
    container.appendChild(el("p", {className: "visual-summary-line", text: summaryLine}));
    if (room.size_source === "synthetic_default") {
      container.appendChild(el("p", {
        className: "hint",
        text: "⚠ 尺寸来源 synthetic_default（320×240 合成默认）：未提供真实 plan/room_sizes，不能假装真实索引尺寸。"
      }));
    }
    if (room.world_view && typeof room.world_view === "object") {
      container.appendChild(el("p", {
        className: "hint",
        text: "世界坐标：" + String(room.world_view.world || "左上角 (0,0)") +
          "；" + String(room.world_view.relation || room.world_view.view || "")
      }));
    }
    if (room.camera_reference !== undefined && room.camera_reference !== null) {
      var cameraRefText = visualCameraReferenceText(room.camera_reference,
        ["relation", "formula", "note"]);
      if (cameraRefText) {
        container.appendChild(el("p", {
          className: "hint visual-camera-reference",
          text: "相机参考 / 历史空框签名：" + cameraRefText
        }));
      }
    }

    /* 房间快速切换（复用已返回视图，无需重新请求） */
    var roomTabs = el("div", {className: "button-row visual-room-tabs"});
    rooms.forEach(function (candidate) {
      var ca = String(candidate.alias || candidate.id);
      var btn = el("button", {
        type: "button",
        className: "small-button" + (ca === alias ? "" : " secondary"),
        text: (ca === alias ? "显示中 " : "") + ca +
          "（" + (Array.isArray(candidate.size) ? candidate.size.join("×") : "?") + "）",
        attrs: {"aria-pressed": ca === alias ? "true" : "false"}
      });
      btn.addEventListener("click", function () {
        state.visual.room.room = ca;
        visualSetControlValue(byId("visualRoomSelect"), ca);
        saveVisualPrefs();
        renderVisualView(view, {fromCache: true});
      });
      roomTabs.appendChild(btn);
    });
    container.appendChild(roomTabs);

    var hasBase = !!validRoomBaseMap(room, data);
    if (room.base_map && typeof room.base_map === "object" &&
        !hasBase && room.base_map.kind === "inline") {
      container.appendChild(el("p", {
        className: "hint",
        text: "⚠ 底图未通过前端校验，显示原创示意框。"
      }));
    }
    var card = el("div", {className: "visual-subcard"});
    card.appendChild(el("h3", {
      text: "房间示意：" + alias + (hasBase ? " · 内联 PNG 底图 + 示意层" : " · 原创示意框（schematic）")
    }));
    renderRoomBaseInfoFromView(room, data);

    var stage = el("div", {className: "visual-room-stage"});
    var inner = el("div", {className: "visual-room-stage-inner"});
    if (hasBase) {
      renderRoomBaseMapImage(room, inner, w, h, data);
    }
    var svgW = Math.max(1, w);
    var svgH = Math.max(1, h);
    var svg = svgEl("svg", {
      "class": "visual-room-svg" + (hasBase ? " visual-has-basemap" : ""),
      width: svgW,
      height: svgH,
      viewBox: "0 0 " + svgW + " " + svgH,
      role: "group",
      tabindex: "0",
      "aria-label": "房间 " + alias + " 示意：" + w + "×" + h +
        "，原点左上角，实体 " + entities.length + " 个；方向键移动光标坐标",
      "data-room-alias": alias
    });
    svg.appendChild(svgEl("title", null,
      "房间 " + alias + " " + w + "×" + h + " · " + scrollMode +
      " · 界面原创示意（非游戏截图）"));
    var uid = "vr" + (++state.visual.activeSvgId);
    var defs = svgEl("defs");
    var hatch = svgEl("pattern", {
      id: uid + "-hatch", width: 12, height: 12,
      patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)"
    });
    hatch.appendChild(svgEl("line", {
      x1: 0, y1: 0, x2: 0, y2: 12,
      stroke: "#d8cfbf", "stroke-width": 2
    }));
    defs.appendChild(hatch);
    svg.appendChild(defs);

    if (!hasBase) {
      svg.appendChild(svgEl("rect", {
        x: 0, y: 0, width: w, height: h, fill: "url(#" + uid + "-hatch)"
      }));
      svg.appendChild(svgEl("text", {
        x: 8, y: Math.max(14, h - 8), "class": "visual-room-label"
      }, visualTruncate("原创示意框（schematic · 非游戏资源）", 46)));
    }

    /* grid */
    var gridStep = Math.max(20, Math.round(Math.max(w, h) / 12));
    var grid = svgEl("g", {"class": "visual-room-grid"});
    for (var gx = gridStep; gx < w; gx += gridStep) {
      grid.appendChild(svgEl("line", {
        x1: gx, y1: 0, x2: gx, y2: h, stroke: "#d8cfbf",
        "stroke-width": 1
      }));
    }
    for (var gy = gridStep; gy < h; gy += gridStep) {
      grid.appendChild(svgEl("line", {
        x1: 0, y1: gy, x2: w, y2: gy, stroke: "#d8cfbf",
        "stroke-width": 1
      }));
    }
    svg.appendChild(grid);
    svg.appendChild(svgEl("rect", {
      x: 0.5, y: 0.5, width: Math.max(1, w - 1), height: Math.max(1, h - 1),
      "class": "visual-room-boundary"
    }));
    /* origin */
    svg.appendChild(svgEl("circle", {
      cx: 0, cy: 0, r: 4, "class": "visual-room-origin"
    }));
    svg.appendChild(svgEl("text", {
      x: 6, y: 14, "class": "visual-axis-label"
    }, "(0,0) 原点"));
    /* axes */
    svg.appendChild(svgEl("line", {
      x1: 0, y1: 0, x2: Math.min(w, 42), y2: 0,
      stroke: "#22546b", "stroke-width": 2
    }));
    svg.appendChild(svgEl("line", {
      x1: 0, y1: 0, x2: 0, y2: Math.min(h, 42),
      stroke: "#22546b", "stroke-width": 2
    }));

    /* viewport rect */
    svg.appendChild(svgEl("rect", {
      x: viewport[0], y: viewport[1], width: vpW, height: vpH,
      "class": "visual-room-viewport"
    }));
    svg.appendChild(svgEl("text", {
      x: Math.max(4, viewport[0] + 4),
      y: Math.max(16, viewport[1] + 16),
      "class": "visual-axis-label"
    }, visualTruncate("视口 x=" + viewport[0] + " y=" + viewport[1] +
      " w=" + vpW + " h=" + vpH +
      (scrollMode === "static" ? " · static 静止视口" : " · 纵向滚动"), 46)));
    /* scroll bounds */
    if (scrollMode === "vertical-scroll") {
      var minY = visualNumber(scrollBounds.min_y) || 0;
      var maxY = visualNumber(scrollBounds.max_y);
      if (maxY === null) {
        maxY = Math.max(0, h - vpH);
      }
      svg.appendChild(svgEl("line", {
        x1: Math.max(2, w - 10), y1: minY + vpH,
        x2: Math.max(2, w - 10), y2: maxY + vpH,
        "class": "visual-room-scroll"
      }));
      svg.appendChild(svgEl("text", {
        x: Math.max(4, w - 180), y: Math.max(16, minY + 14),
        "class": "visual-axis-label"
      }, visualTruncate("↕ 纵向滚动 min_y=" + minY + " max_y=" + maxY, 43)));
      svg.appendChild(svgEl("text", {
        x: Math.max(4, w - 180), y: Math.max(30, Math.min(h - 4, maxY + vpH + 12)),
        "class": "visual-axis-label"
      }, visualTruncate("scroll_bounds " + minY + ".." + maxY, 43)));
    } else {
      svg.appendChild(svgEl("text", {
        x: 6, y: 28, "class": "visual-axis-label"
      }, "▢ static：房间高度 ≤ 视口高，无纵向滚动"));
    }

    /* cursor marker */
    var cursor = svgEl("g", {
      "class": "visual-cursor-marker", visibility: "hidden"
    });
    cursor.appendChild(svgEl("line", {x1: -8, y1: 0, x2: 8, y2: 0}));
    cursor.appendChild(svgEl("line", {x1: 0, y1: -8, x2: 0, y2: 8}));
    cursor.appendChild(svgEl("circle", {r: 2, cx: 0, cy: 0}));
    svg.appendChild(cursor);

    var entityGroups = {};
    entities.forEach(function (entity, index) {
      var seq = Object.prototype.hasOwnProperty.call(orderMap, entity.ref)
        ? orderMap[entity.ref] : (index + 1);
      entity._seq = seq;
      var box = Array.isArray(entity.trigger_box) && entity.trigger_box.length === 4
        ? entity.trigger_box : [
          entity.x - entity.range, entity.y - entity.range,
          entity.x + entity.range, entity.y + entity.range
        ];
      var isRisky = !!riskRefs[entity.ref];
      var group = svgEl("g", {
        "class": "visual-entity-group " + entity.kind +
          (isRisky ? " risky" : ""),
        tabindex: "0",
        role: "button",
        "data-entity-ref": entity.ref,
        "aria-label": (entity.kind === "door" ? "门 " : "NPC ") + entity.id +
          " · 顺序 #" + seq + " · (" + entity.x + "," + entity.y + ") " +
          visualViewCoordText(entity.x, entity.y, viewport) +
          (entity.kind === "npc" ? " · range " + entity.range : "") +
          " · 点击选中并量测"
      });
      group.appendChild(svgEl("title", null,
        entity.ref + " · " + entity.kind + " " + entity.id + " · 顺序 #" +
        seq + " · 世界坐标 (" + entity.x + ", " + entity.y + ") · " +
        visualViewCoordText(entity.x, entity.y, viewport) +
        (entity.kind === "npc" ? " · range " + entity.range : "") +
        (entity.kind === "door" && entity.to
          ? " · 目标房间 " + String(entity.to) : "") +
        " · 触发框 [" + box.join(", ") + "]"));
      group.appendChild(svgEl("rect", {
        x: box[0], y: box[1], width: Math.max(0, box[2] - box[0]),
        height: Math.max(0, box[3] - box[1]),
        "class": "visual-entity-box " + entity.kind + (isRisky ? " risky" : "")
      }));
      if (entity.kind === "door") {
        var poly = [
          entity.x + "," + (entity.y - 9),
          (entity.x + 9) + "," + entity.y,
          entity.x + "," + (entity.y + 9),
          (entity.x - 9) + "," + entity.y
        ].join(" ");
        group.appendChild(svgEl("polygon", {
          points: poly, "class": "visual-entity-shape door"
        }));
      } else {
        group.appendChild(svgEl("circle", {
          cx: entity.x, cy: entity.y, r: 9,
          "class": "visual-entity-shape npc"
        }));
      }
      group.appendChild(svgEl("text", {
        x: entity.x + 12, y: entity.y - 8, "class": "visual-entity-label"
      }, visualTruncate((entity.kind === "door" ? "▭ " : "◆ ") + entity.id, 24)));
      group.appendChild(svgEl("text", {
        x: entity.x + 12, y: entity.y + 10, "class": "visual-entity-label"
      }, visualTruncate("#" + seq + " (" + entity.x + "," + entity.y + ")", 26)));
      if (entity.kind === "npc") {
        group.appendChild(svgEl("text", {
          x: entity.x + 12, y: entity.y + 24, "class": "visual-entity-label"
        }, "range " + entity.range));
      } else {
        if (Array.isArray(entity.spawn) && entity.spawn.length >= 2) {
          var sx = visualNumber(entity.spawn[0]) || 0;
          var sy = visualNumber(entity.spawn[1]) || 0;
          group.appendChild(svgEl("line", {
            x1: entity.x, y1: entity.y, x2: sx, y2: sy,
            stroke: "#22546b", "stroke-width": 1, "stroke-dasharray": "3 2"
          }));
          group.appendChild(svgEl("circle", {
            cx: sx, cy: sy, r: 3, "class": "visual-entity-spawn"
          }));
          group.appendChild(svgEl("text", {
            x: sx + 5, y: sy - 4, "class": "visual-entity-label"
          }, visualTruncate("spawn (" + sx + "," + sy + ")", 24)));
        }
        group.appendChild(svgEl("text", {
          x: entity.x + 12, y: entity.y + 24, "class": "visual-entity-label"
        }, visualTruncate("→ " + String(entity.to || "?"), 24)));
      }
      if (isRisky) {
        group.appendChild(svgEl("text", {
          x: entity.x - 16, y: entity.y - 12, "class": "visual-entity-risk"
        }, "⚠"));
      }
      if (state.visual.highlight && state.visual.highlight === entity.ref) {
        group.classList.add("selected");
      }
      function activateEntity(ev) {
        if (ev) {
          ev.stopPropagation();
        }
        selectRoomEntity(alias, entity, room, w, h, entities, viewport);
      }
      group.addEventListener("click", activateEntity);
      group.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          activateEntity(ev);
        } else if (ev.key === "ArrowRight" || ev.key === "ArrowLeft" ||
            ev.key === "ArrowUp" || ev.key === "ArrowDown") {
          ev.preventDefault();
          var step = ev.shiftKey ? 10 : 1;
          state.visual.room.cursor = {
            x: entity.x + (ev.key === "ArrowRight" ? step
              : (ev.key === "ArrowLeft" ? -step : 0)),
            y: entity.y + (ev.key === "ArrowDown" ? step
              : (ev.key === "ArrowUp" ? -step : 0))
          };
          updateRoomCursorReadout(alias, w, h, room, viewport);
        }
      });
      entityGroups[entity.ref] = group;
      svg.appendChild(group);
    });

    var cursorState = state.visual.room.cursor;
    var cursorMarker = cursor;
    function moveCursorMarker(x, y) {
      cursorMarker.setAttribute("visibility", "visible");
      cursorMarker.setAttribute("transform", "translate(" + x + "," + y + ")");
    }
    function updateCoordReadout(x, y) {
      var readout = byId("visualCoordReadout");
      if (readout) {
        var coordOrigin = visualViewOrigin(viewport);
        readout.textContent = "(" + x + ", " + y + ") 世界坐标 · view=(" +
          (x - coordOrigin.x) + ", " + (y - coordOrigin.y) + ") · 房间 " +
          alias + " " + w + "×" + h + " · 视口 [" + viewport.join(", ") + "]";
      }
    }
    function handlePointer(ev) {
      var point = svgWorldPoint(svg, w, h, ev.clientX, ev.clientY);
      state.visual.room.cursor = point;
      moveCursorMarker(point.x, point.y);
      updateCoordReadout(point.x, point.y);
    }
    svg.addEventListener("pointermove", handlePointer);
    svg.addEventListener("mousemove", handlePointer);
    svg.addEventListener("click", function (ev) {
      handlePointer(ev);
    });
    svg.addEventListener("keydown", function (ev) {
      var keys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];
      if (keys.indexOf(ev.key) < 0) {
        return;
      }
      ev.preventDefault();
      var cur = state.visual.room.cursor || {x: 0, y: 0};
      var step = ev.shiftKey ? 10 : 1;
      var x = cur.x + (ev.key === "ArrowRight" ? step
        : (ev.key === "ArrowLeft" ? -step : 0));
      var y = cur.y + (ev.key === "ArrowDown" ? step
        : (ev.key === "ArrowUp" ? -step : 0));
      x = Math.max(0, Math.min(w, x));
      y = Math.max(0, Math.min(h, y));
      state.visual.room.cursor = {x: x, y: y};
      moveCursorMarker(x, y);
      updateCoordReadout(x, y);
    });
    if (cursorState) {
      moveCursorMarker(cursorState.x, cursorState.y);
      updateCoordReadout(cursorState.x, cursorState.y);
    }
    inner.appendChild(svg);
    stage.appendChild(inner);
    card.appendChild(stage);
    if (hasBase && room.base_map && typeof room.base_map === "object") {
      card.appendChild(el("p", {
        className: "hint",
        text: "底图信息：inline PNG · " + String(room.base_map.name || "") +
          " · sha256 " + M.visualFormatSha(room.base_map.sha256 || "", 12) +
          " · " + String(room.base_map.size_bytes || "?") +
          " 字节（仅前端内存渲染；不写入磁盘）"
      }));
    }
    container.appendChild(card);

    /* 实体选择与量测 */
    var measureCard = el("div", {className: "visual-subcard"});
    measureCard.appendChild(el("h3", {
      text: "实体列表与量测（点击 / Enter 选中；列表支持 ↑↓ 切换；SVG 方向键移动坐标）"
    }));
    if (!entities.length) {
      measureCard.appendChild(el("p", {
        className: "hint", text: "当前房间没有 NPC 或门实体。"
      }));
    } else {
      var entityList = el("ul", {className: "visual-list-buttons"});
      var buttons = [];
      entities.forEach(function (entity, index) {
        var li = el("li");
        var isSel = state.visual.highlight === entity.ref;
        var btn = el("button", {
          type: "button",
          text: "#" + entity._seq + " " +
            (entity.kind === "door" ? "▭ 门 " : "◆ NPC ") + entity.id +
            " · (" + entity.x + "," + entity.y + ")" +
            " · " + visualViewCoordText(entity.x, entity.y, viewport) +
            (entity.kind === "npc" ? " · range " + entity.range : "") +
            (entity.kind === "door" && entity.to
              ? " · → " + String(entity.to) : ""),
          attrs: {
            "aria-pressed": isSel ? "true" : "false",
            "data-entity-ref": entity.ref
          }
        });
        if (isSel) {
          btn.classList.add("visual-highlight");
        }
        btn.addEventListener("click", function () {
          selectRoomEntity(alias, entity, room, w, h, entities, viewport);
        });
        btn.addEventListener("keydown", function (ev) {
          if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
            ev.preventDefault();
            var dir = ev.key === "ArrowDown" ? 1 : -1;
            var nextIndex = (index + dir + buttons.length) % buttons.length;
            var next = buttons[nextIndex];
            next.focus();
            next.click();
          }
        });
        li.appendChild(btn);
        entityList.appendChild(li);
        buttons.push(btn);
      });
      measureCard.appendChild(entityList);
    }
    var baseMapNote = room.geometry && Array.isArray(room.geometry) && room.geometry.length
      ? " · geometry 结论 " + room.geometry.length + " 条（见风险）" : "";
    measureCard.appendChild(el("p", {
      className: "hint",
      text: "排序来自 room.order；门显示目标房间与 spawn 点；触发框为 NPC [x-r, y-r, x+r, y+r] / 门半径 80px。" + baseMapNote
    }));
    container.appendChild(measureCard);

    /* 风险 */
    var riskCard = el("div", {className: "visual-subcard"});
    riskCard.appendChild(el("h3", {text: "风险（overlap / offscreen / out_of_bounds / unreachable 等）"}));
    if (!risks.length) {
      riskCard.appendChild(el("p", {className: "hint", text: "当前房间未发现静态风险。"}));
    } else {
      var rlist = el("ul", {className: "visual-risk-list"});
      risks.forEach(function (risk) {
        if (!risk || typeof risk !== "object") {
          return;
        }
        var severity = String(risk.severity || "warning").toLowerCase();
        var li = el("li");
        var sevGlyph = severity === "error" ? "✗" : (severity === "warning" ? "⚠" : "ℹ");
        var sevLabel = severity === "error" ? "错误" : (severity === "warning" ? "警告" : "提示");
        li.appendChild(el("span", {
          className: "visual-badge " + severity,
          text: sevGlyph + " " + sevLabel
        }));
        li.appendChild(document.createTextNode(
          " " + String(risk.kind || "risk") + "：" + String(risk.detail || "")));
        (Array.isArray(risk.refs) ? risk.refs : []).forEach(function (ref) {
          var btn = el("button", {
            type: "button",
            className: "visual-ref-button",
            text: String(ref)
          });
          btn.addEventListener("click", function () {
            locateDefinition(ref);
          });
          li.appendChild(document.createTextNode(" "));
          li.appendChild(btn);
        });
        rlist.appendChild(li);
      });
      riskCard.appendChild(rlist);
    }
    container.appendChild(riskCard);

    /* 当前房间的坐标读数清理/提示 */
    if (!state.visual.room.cursor) {
      var cr = byId("visualCoordReadout");
      if (cr) {
        cr.textContent = "(x, y) — · 房间 " + alias + " " + w + "×" + h +
          " · 视口 [" + viewport.join(", ") + "]" +
          "（移动鼠标或聚焦 SVG 按方向键）";
      }
    }
    var mr = byId("visualMeasureReadout");
    if (mr && state.visual.room.selectedEntity) {
      var selectedEntity = entities.filter(function (e) {
        return e.ref === state.visual.room.selectedEntity;
      })[0];
      if (selectedEntity) {
        updateRoomMeasureReadout(alias, selectedEntity, w, h, viewport);
      }
    }
  }

  function selectRoomEntity(alias, entity, room, w, h, entities, viewport) {
    state.visual.room.selectedEntity = entity.ref;
    state.visual.highlight = entity.ref;
    saveVisualPrefs();
    var svg = document.querySelector("#visualResult .visual-room-svg");
    if (svg) {
      var groups = svg.querySelectorAll(".visual-entity-group");
      Array.prototype.forEach.call(groups, function (g) {
        var ref = g.getAttribute("data-entity-ref");
        if (ref === entity.ref) {
          g.classList.add("selected");
        } else {
          g.classList.remove("selected");
        }
      });
    }
    var buttons = document.querySelectorAll(
      "#visualResult .visual-list-buttons button[data-entity-ref]");
    Array.prototype.forEach.call(buttons, function (btn) {
      var selected = btn.getAttribute("data-entity-ref") === entity.ref;
      btn.setAttribute("aria-pressed", selected ? "true" : "false");
      if (selected) {
        btn.classList.add("visual-highlight");
      } else {
        btn.classList.remove("visual-highlight");
      }
    });
    state.visual.room.cursor = {x: entity.x, y: entity.y};
    updateRoomCursorReadout(alias, w, h, room, viewport);
    updateRoomMeasureReadout(alias, entity, w, h, viewport);
  }

  function updateRoomCursorReadout(alias, w, h, room, viewport) {
    var cursor = state.visual.room.cursor;
    if (!cursor) {
      return;
    }
    var readout = byId("visualCoordReadout");
    if (readout) {
      var vp = Array.isArray(viewport) && viewport.length === 4
        ? viewport : visualRoomViewport(room, w, h);
      var origin = visualViewOrigin(vp);
      readout.textContent = "(" + cursor.x + ", " + cursor.y +
        ") 世界坐标 · view=(" + (cursor.x - origin.x) + ", " +
        (cursor.y - origin.y) + ") · 房间 " + alias + " " + w + "×" + h +
        " · 视口 [" + vp.join(", ") + "]";
    }
    var svg = document.querySelector("#visualResult .visual-room-svg");
    if (svg) {
      var marker = svg.querySelector(".visual-cursor-marker");
      if (marker) {
        marker.setAttribute("visibility", "visible");
        marker.setAttribute("transform",
          "translate(" + cursor.x + "," + cursor.y + ")");
      }
    }
  }

  function updateRoomMeasureReadout(alias, entity, w, h, viewport) {
    var host = byId("visualMeasureReadout");
    if (!host) {
      return;
    }
    var vp = Array.isArray(viewport) && viewport.length === 4
      ? viewport : [0, 0, w, h];
    var box = Array.isArray(entity.trigger_box) && entity.trigger_box.length === 4
      ? entity.trigger_box
      : [entity.x - entity.range, entity.y - entity.range,
        entity.x + entity.range, entity.y + entity.range];
    var width = Math.max(0, box[2] - box[0]);
    var height = Math.max(0, box[3] - box[1]);
    var origin = visualViewOrigin(vp);
    var text = "选中 " + entity.ref + " · " + (entity.kind === "door" ? "门" : "NPC") +
      " " + entity.id + " · 顺序 #" + entity._seq +
      " · 坐标 (" + entity.x + ", " + entity.y + ") · view=(" +
      (entity.x - origin.x) + ", " + (entity.y - origin.y) + ")";
    if (entity.kind === "npc") {
      text += " · range " + entity.range;
    } else {
      text += " · 目标房间 " + String(entity.to || "—") +
        " · spawn " + (Array.isArray(entity.spawn)
          ? "(" + entity.spawn.join(", ") + ")" : "—");
    }
    text += " · 触发框 [" + box.join(", ") + "] · 量测 " +
      width + "×" + height + " px";
    host.textContent = text;
  }

  /* ------------------------------------------------------------------ *
   * session 视图：轨迹步骤、阻塞、对比与值域
   * ------------------------------------------------------------------ */

  function sessionValuesText(values) {
    values = values && typeof values === "object" ? values : {};
    var alive = values.alive && typeof values.alive === "object"
      ? values.alive : {};
    var aliveText = Object.keys(alive).sort().map(function (nid) {
      return nid + "=" + (alive[nid] ? "true" : "false");
    }).join(", ") || "—";
    return [
      "state=" + String(values.state === undefined ? "—" : values.state),
      "alive={" + aliveText + "}",
      "flag_code=" + (values.flag_code === null || values.flag_code === undefined
        ? "—" : String(values.flag_code)),
      "persistence=" + String(values.persistence === undefined
        ? "—" : values.persistence)
    ].join(" · ");
  }

  function sessionStatusLabel(status) {
    var key = String(status || "").toLowerCase();
    if (key === "ok") {
      return "正常";
    }
    if (key === "blocked") {
      return "阻塞";
    }
    if (key === "info") {
      return "提示";
    }
    return key || "未知";
  }

  function sessionStepTable(steps, options) {
    options = options || {};
    var wrap = el("div", {className: "visual-table-wrap"});
    var table = el("table", {className: "data-table visual-step-table"});
    var thead = el("thead");
    var headRow = el("tr");
    ["step", "event", "from→to", "condition", "status",
      "diagnostic / note", "values", "links"].forEach(function (name) {
      headRow.appendChild(el("th", {attrs: {scope: "col"}, text: name}));
    });
    thead.appendChild(headRow);
    table.appendChild(thead);
    var tbody = el("tbody");
    if (!Array.isArray(steps) || !steps.length) {
      var emptyRow = el("tr");
      emptyRow.appendChild(el("td", {
        attrs: {colspan: "8"},
        className: "hint",
        text: options.emptyText || "没有步骤（trace 为空）。"
      }));
      tbody.appendChild(emptyRow);
    } else {
      steps.forEach(function (step, index) {
        if (!step || typeof step !== "object") {
          return;
        }
        var status = String(step.status || "info").toLowerCase();
        var tr = el("tr", {className: "visual-step-row status-" + status});
        tr.dataset.stepIndex = String(index);
        if (status === "blocked") {
          tr.classList.add("visual-step-blocked");
        } else if (status === "info") {
          tr.classList.add("visual-step-info");
        }
        if (options.divergenceIndex === index) {
          tr.classList.add("visual-step-divergent");
        }
        var stepNo = step.step !== undefined ? String(step.step)
          : String(index + 1);
        tr.appendChild(el("td", {
          text: stepNo + (options.divergenceIndex === index ? " ≠ 分叉" : "")
        }));
        var eventCell = el("td");
        eventCell.appendChild(el("strong", {
          className: "visual-trace-event",
          text: String(step.event || step.event_type || "—")
        }));
        if (step.event_type) {
          eventCell.appendChild(document.createTextNode(" · " + String(step.event_type)));
        }
        tr.appendChild(eventCell);
        tr.appendChild(el("td", {
          text: String(step.from === undefined ? "—" : step.from) + " → " +
            String(step.to === undefined ? "—" : step.to)
        }));
        var cond = step.condition === null || step.condition === undefined
          ? "*" : String(step.condition);
        if (step.matched_transition) {
          cond += " · matched " + String(step.matched_transition);
        }
        tr.appendChild(el("td", {text: cond}));
        var statusCell = el("td");
        statusCell.appendChild(visualStatusBadgeNode(status,
          sessionStatusLabel(status) + "（" + status + "）"));
        tr.appendChild(statusCell);
        var diagCell = el("td");
        if (step.diagnostic) {
          diagCell.appendChild(el("span", {text: "诊断：" + String(step.diagnostic)}));
        }
        if (step.note) {
          if (diagCell.firstChild) {
            diagCell.appendChild(el("br"));
          }
          diagCell.appendChild(el("span", {text: "说明：" + String(step.note)}));
        }
        if (!diagCell.firstChild) {
          diagCell.textContent = "—";
        }
        tr.appendChild(diagCell);
        tr.appendChild(el("td", {text: sessionValuesText(step.values)}));
        var linksCell = el("td");
        var links = Array.isArray(step.links) ? step.links : [];
        if (!links.length) {
          linksCell.textContent = "—";
        } else {
          links.forEach(function (ref) {
            var btn = el("button", {
              type: "button",
              className: "visual-ref-button",
              text: String(ref)
            });
            btn.addEventListener("click", function () {
              locateDefinition(ref);
            });
            linksCell.appendChild(btn);
            linksCell.appendChild(document.createTextNode(" "));
          });
        }
        tr.appendChild(linksCell);
        if (status === "blocked") {
          var mark = el("span", {className: "hint", text: " ✗ 阻塞"});
          tr.firstChild.appendChild(mark);
        }
        tbody.appendChild(tr);
      });
    }
    table.appendChild(tbody);
    wrap.appendChild(table);
    return wrap;
  }

  function renderSessionBlockedCallout(container, blocked, label) {
    if (!blocked || typeof blocked !== "object") {
      return;
    }
    var callout = el("div", {className: "visual-blocked-callout"});
    callout.appendChild(el("strong", {
      text: "✗ " + (label || "首个阻塞") + " · 第 " +
        String(blocked.step !== undefined ? blocked.step : "?") + " 步" +
        (blocked.index !== undefined ? "（索引 " + blocked.index + "）" : "")
    }));
    if (blocked.reason) {
      callout.appendChild(el("p", {
        text: "原因/诊断：" + String(blocked.reason)
      }));
    }
    var refs = Array.isArray(blocked.links) ? blocked.links.slice()
      : (blocked.link ? [blocked.link] : []);
    if (refs.length) {
      var row = el("div", {className: "button-row"});
      row.appendChild(el("span", {text: "定位定义："}));
      refs.forEach(function (ref) {
        var btn = el("button", {
          type: "button",
          className: "visual-ref-button",
          text: String(ref)
        });
        btn.addEventListener("click", function () {
          locateDefinition(ref);
        });
        row.appendChild(btn);
      });
      callout.appendChild(row);
    }
    container.appendChild(callout);
  }

  function renderDomainBox(title, entries) {
    var box = el("div", {className: "visual-domain-box"});
    box.appendChild(el("h5", {text: title}));
    var ul = el("ul");
    Object.keys(entries).forEach(function (key) {
      var value = entries[key];
      var text;
      if (Array.isArray(value)) {
        text = value.length ? value.map(function (v) {
          return v === null || v === undefined ? "null" : String(v);
        }).join("、") : "（空）";
      } else if (value && typeof value === "object") {
        text = Object.keys(value).map(function (k) {
          return k + "=" + String(value[k]);
        }).join("、");
      } else {
        text = value === null || value === undefined ? "—" : String(value);
      }
      ul.appendChild(el("li", {text: key + "：" + text}));
    });
    box.appendChild(ul);
    return box;
  }

  function renderSessionView(container, view, data) {
    var steps = Array.isArray(data.steps) ? data.steps : [];
    var summary = "patch_id " + String(data.patch_id || "—") +
      " · persistence " + String(data.persistence || "—") +
      " · initial " + String(data.initial || "—") +
      " · final_state " + String(data.final_state || "—") +
      " · 步骤 " + steps.length;
    container.appendChild(el("p", {className: "visual-summary-line", text: summary}));
    if (data.first_blocked) {
      renderSessionBlockedCallout(container, data.first_blocked, "首个阻塞");
    } else if (steps.length) {
      container.appendChild(el("p", {
        className: "hint",
        text: "✓ 当前 trace 无阻塞步骤（声明层模拟；实机存读档待前台验证）。"
      }));
    }
    var card = el("div", {className: "visual-subcard"});
    card.appendChild(el("h3", {text: "步骤表（轨迹 A）"}));
    card.appendChild(el("p", {
      className: "hint",
      text: "状态编码：✓ 正常 · ✗ 阻塞 · ℹ 提示；condition 显示 require 状态或 * 无守卫；点击 links 可定位定义。"
    }));
    card.appendChild(sessionStepTable(steps, {
      emptyText: "trace 为空：在上方构造事件并点击「从当前 trace 步进」。"
    }));
    container.appendChild(card);

    if (data.compare && typeof data.compare === "object") {
      var compare = data.compare;
      var compareCard = el("div", {className: "visual-subcard"});
      compareCard.appendChild(el("h3", {text: "A/B 轨迹对比（compare）"}));
      var stepsB = Array.isArray(compare.steps_b) ? compare.steps_b
        : (data.trace_b && Array.isArray(data.trace_b.steps)
          ? data.trace_b.steps : []);
      var div = compare.first_divergence;
      var divIndex = div && typeof div === "object" &&
        div.index !== undefined ? Number(div.index) : -1;
      if (!div) {
        compareCard.appendChild(el("p", {
          className: "hint",
          text: "✓ 两条轨迹完全一致（无首次分叉）；A 步数 " +
            String(compare.event_count_a !== undefined
              ? compare.event_count_a : steps.length) +
            " · B 步数 " + String(compare.event_count_b !== undefined
              ? compare.event_count_b : stepsB.length)
        }));
      } else {
        var divBox = el("div", {className: "visual-blocked-callout"});
        divBox.appendChild(el("strong", {
          text: "≠ 首次分叉 · 第 " + String(div.step !== undefined
            ? div.step : (div.index + 1)) + " 步 · 字段 " +
            String(div.field || "state")
        }));
        divBox.appendChild(el("p", {
          text: "A=" + visualSummarizeValue(div.a, 200) +
            " ↔ B=" + visualSummarizeValue(div.b, 200) +
            (div.reason ? " · " + String(div.reason) : "")
        }));
        if (div.event || div.event_a || div.event_b) {
          var evA = div.event && typeof div.event === "object"
            ? div.event.a : div.event_a;
          var evB = div.event && typeof div.event === "object"
            ? div.event.b : div.event_b;
          divBox.appendChild(el("p", {
            className: "hint",
            text: "事件 A=" + String(evA || "—") + " · 事件 B=" +
              String(evB || "—")
          }));
        }
        var divLinks = Array.isArray(div.links) ? div.links : [];
        if (divLinks.length) {
          var linkRow = el("div", {className: "button-row"});
          linkRow.appendChild(el("span", {text: "定位定义："}));
          divLinks.forEach(function (ref) {
            var btn = el("button", {
              type: "button",
              className: "visual-ref-button",
              text: String(ref)
            });
            btn.addEventListener("click", function () {
              locateDefinition(ref);
            });
            linkRow.appendChild(btn);
          });
          divBox.appendChild(linkRow);
        }
        compareCard.appendChild(divBox);
      }
      if (data.trace_b && data.trace_b.first_blocked) {
        renderSessionBlockedCallout(compareCard,
          data.trace_b.first_blocked, "轨迹 B 首个阻塞");
      }
      compareCard.appendChild(el("h4", {text: "轨迹 B（候选 trace_b）步骤"}));
      compareCard.appendChild(sessionStepTable(stepsB, {
        divergenceIndex: divIndex,
        emptyText: "候选 B 轨迹为空。"
      }));
      compareCard.appendChild(el("p", {
        className: "hint",
        text: "轨迹 A 与 B 共用同一模型/状态机；首个分叉以 ≠ 与文字说明高亮，不只用颜色。"
      }));
      container.appendChild(compareCard);
    }

    var domainsCard = el("div", {className: "visual-subcard"});
    domainsCard.appendChild(el("h3", {text: "状态域与值域（state_domains / value_domains）"}));
    var domains = el("div", {className: "visual-domains"});
    if (data.state_domains && typeof data.state_domains === "object") {
      domains.appendChild(renderDomainBox("state_domains",
        data.state_domains));
    }
    if (data.value_domains && typeof data.value_domains === "object") {
      domains.appendChild(renderDomainBox("value_domains",
        data.value_domains));
    }
    if (!domains.firstChild) {
      domainsCard.appendChild(el("p", {className: "hint", text: "无值域数据。"}));
    } else {
      domainsCard.appendChild(domains);
    }
    container.appendChild(domainsCard);

    if (Array.isArray(data.notes) && data.notes.length) {
      var notesCard = el("div", {className: "visual-subcard"});
      notesCard.appendChild(el("h3", {text: "说明"}));
      var nlist = el("ul", {className: "visual-next-steps"});
      data.notes.forEach(function (note) {
        nlist.appendChild(el("li", {text: String(note)}));
      });
      notesCard.appendChild(nlist);
      container.appendChild(notesCard);
    }
  }

  /* ------------------------------------------------------------------ *
   * text 视图：原创对话框预览、分页、选择、头像、控制序列与错误
   * ------------------------------------------------------------------ */

  function visualTextEntries(data) {
    var out = [];
    if (!data || typeof data !== "object") {
      return out;
    }
    function pushField(npcId, field, preview) {
      if (!preview || typeof preview !== "object") {
        return;
      }
      out.push({
        npc: String(npcId),
        field: String(field),
        preview: preview
      });
    }
    function processEntry(npcId, entry) {
      if (!entry || typeof entry !== "object") {
        return;
      }
      if (entry.texts && typeof entry.texts === "object") {
        var keys = ["prompt", "yes_text", "no_text"].concat(Object.keys(entry.texts));
        var seen = {};
        keys.forEach(function (key) {
          if (seen[key]) {
            return;
          }
          seen[key] = true;
          if (entry.texts[key] && typeof entry.texts[key] === "object") {
            pushField(npcId, key, entry.texts[key]);
          }
        });
        return;
      }
      if (Array.isArray(entry.fields)) {
        entry.fields.forEach(function (item, idx) {
          if (!item || typeof item !== "object") {
            return;
          }
          var preview = item.preview && typeof item.preview === "object"
            ? item.preview : item;
          var identity = preview.preview_identity &&
            typeof preview.preview_identity === "object"
            ? preview.preview_identity : {};
          pushField(npcId, item.field || item.text_field ||
            identity.text_field || ("field" + idx), preview);
        });
      }
      var fieldKeys = ["prompt", "yes_text", "no_text"];
      Object.keys(entry).forEach(function (key) {
        if (fieldKeys.indexOf(key) >= 0) {
          return;
        }
        var value = entry[key];
        if (value && typeof value === "object" &&
            (Array.isArray(value.pages) || typeof value.raw === "string")) {
          fieldKeys.push(key);
        }
      });
      fieldKeys.forEach(function (key) {
        var value = entry[key];
        if (value && typeof value === "object" &&
            (Array.isArray(value.pages) || typeof value.raw === "string" ||
              typeof value.expanded === "string")) {
          pushField(npcId, key, value);
        }
      });
    }
    if (Array.isArray(data.npcs)) {
      data.npcs.forEach(function (entry, idx) {
        if (!entry || typeof entry !== "object") {
          return;
        }
        processEntry(entry.id !== undefined ? entry.id
          : (entry.npc !== undefined ? entry.npc : "npc" + idx), entry);
      });
    } else if (data.npcs && typeof data.npcs === "object") {
      var order = Array.isArray(data.npc_order)
        ? data.npc_order.slice() : Object.keys(data.npcs);
      order.forEach(function (nid) {
        if (Object.prototype.hasOwnProperty.call(data.npcs, nid)) {
          processEntry(nid, data.npcs[nid]);
        }
      });
      Object.keys(data.npcs).forEach(function (nid) {
        if (order.indexOf(nid) < 0) {
          processEntry(nid, data.npcs[nid]);
        }
      });
    }
    if (Array.isArray(data.fields) && !out.length) {
      data.fields.forEach(function (item, idx) {
        if (!item || typeof item !== "object") {
          return;
        }
        if (item.texts && typeof item.texts === "object") {
          processEntry(item.id !== undefined ? item.id
            : (item.npc !== undefined ? item.npc : "npc" + idx), item);
          return;
        }
        if (Array.isArray(item.fields)) {
          processEntry(item.id !== undefined ? item.id
            : (item.npc !== undefined ? item.npc : "npc" + idx), item);
          return;
        }
        var preview = item.preview && typeof item.preview === "object"
          ? item.preview : item;
        var identity = preview.preview_identity &&
          typeof preview.preview_identity === "object"
          ? preview.preview_identity : {};
        pushField(item.npc !== undefined ? item.npc
          : (item.npc_id !== undefined ? item.npc_id
            : (item.id !== undefined ? item.id
              : (identity.npc !== undefined ? identity.npc : "npc" + idx))),
          item.field !== undefined ? item.field
            : (item.text_field !== undefined ? item.text_field
              : (identity.text_field !== undefined ? identity.text_field : "prompt")),
          preview);
      });
    }
    return out;
  }

  function visualPreviewKey(npc, field) {
    return String(npc) + "\u0000" + String(field);
  }

  function visualActivePreviewKey() {
    var active = state.visual.text.activePreview;
    if (!active) {
      return "";
    }
    return visualPreviewKey(active.npc, active.field);
  }

  function visualUpdateTextExportHint() {
    var hint = byId("visualTextExportHint");
    if (!hint) {
      return;
    }
    var active = state.visual.text.activePreview;
    if (!active || !active.preview) {
      hint.textContent = "刷新 text 视图后选择要导出的预览字段。";
      return;
    }
    var identity = active.preview.preview_identity || {};
    hint.textContent = "当前导出预览：" + String(active.npc) + "." +
      String(active.field) + " · language=" +
      String(identity.language || state.visual.text.language) +
      " · font=" + String(identity.font || state.visual.text.font) +
      " · line_width=" + String(identity.line_width !== undefined
        ? identity.line_width : "默认") +
      " · defn_sha256=" + M.visualFormatSha(identity.defn_sha256 || "", 12);
  }

  function applyTextActivePreview() {
    var activeKey = visualActivePreviewKey();
    var cards = document.querySelectorAll(
      "#visualResult .visual-dialog-card[data-text-preview-key]");
    Array.prototype.forEach.call(cards, function (card) {
      var key = card.getAttribute("data-text-preview-key");
      if (key === activeKey) {
        card.classList.add("visual-active-preview");
      } else {
        card.classList.remove("visual-active-preview");
      }
      var btn = card.querySelector(".visual-preview-select");
      if (btn) {
        btn.textContent = key === activeKey ? "当前导出预览" : "设为导出预览";
        btn.setAttribute("aria-pressed",
          key === activeKey ? "true" : "false");
      }
    });
    visualUpdateTextExportHint();
  }

  function visualDialogBox(entry) {
    var preview = entry.preview || {};
    var box = preview.box && typeof preview.box === "object"
      ? preview.box : {};
    var choice = preview.choice && typeof preview.choice === "object"
      ? preview.choice : {};
    var avatarPx = Number(choice.avatar_reserved_px !== undefined
      ? choice.avatar_reserved_px : box.avatar_reserved_px);
    if (!isFinite(avatarPx) || avatarPx < 0) {
      avatarPx = 0;
    }
    var frame = el("div", {className: "visual-dialog-frame"});
    var dialog = el("div", {className: "visual-dialog-box"});
    var pages = Array.isArray(preview.pages) ? preview.pages : [];
    if (!pages.length) {
      var fallback = preview.expanded !== undefined
        ? String(preview.expanded) : String(preview.raw || "");
      if (fallback) {
        pages = [{
          lines: fallback.split("\n").map(function (line) {
            return {text: line, visible_text: line};
          }),
          terminator: null
        }];
      }
    }
    if (!pages.length) {
      dialog.appendChild(el("p", {
        className: "hint",
        text: "（无页面数据）"
      }));
    } else {
      pages.forEach(function (page, pageIndex) {
        if (!page || typeof page !== "object") {
          return;
        }
        var pageBox = el("div", {className: "visual-dialog-page"});
        var termText = page.terminator === "/%%"
          ? "终止符 /%%（末页终止）"
          : (page.terminator === "/" ? "终止符 /（翻页）" : "末页（无终止符）");
        pageBox.appendChild(el("div", {
          className: "visual-page-label",
          text: "第 " + ((page.index !== undefined ? Number(page.index) : pageIndex) + 1) +
            " 页 · " + termText
        }));
        var lines = Array.isArray(page.lines) ? page.lines : [];
        if (!lines.length) {
          pageBox.appendChild(el("div", {
            className: "visual-dialog-line",
            text: "（本页空行）"
          }));
        }
        lines.forEach(function (line) {
          if (!line || typeof line !== "object") {
            line = {visible_text: String(line === undefined ? "" : line)};
          }
          var visible = line.visible_text !== undefined && line.visible_text !== null
            ? String(line.visible_text)
            : (line.text !== undefined && line.text !== null
              ? String(line.text) : "");
          var lineEl = el("div", {className: "visual-dialog-line"});
          if (line.overflow) {
            lineEl.classList.add("overflow");
          }
          var missing = Array.isArray(line.missing_glyphs)
            ? line.missing_glyphs : [];
          if (missing.length) {
            lineEl.classList.add("missing-glyph");
          }
          lineEl.appendChild(document.createTextNode(visible));
          if (line.overflow) {
            lineEl.appendChild(el("span", {
              className: "visual-line-badge",
              text: "⚠ 溢出（长度 " + String(line.length !== undefined
                ? line.length : visible.length) + " > 行宽 " +
                String(preview.preview_identity && preview.preview_identity.line_width !== undefined
                  ? preview.preview_identity.line_width
                  : (entry.preview && entry.preview.box
                    ? entry.preview.box.line_width || "?" : "?")) + "）"
            }));
          }
          if (missing.length) {
            lineEl.appendChild(el("span", {
              className: "visual-line-badge",
              text: "□ 缺字：" + missing.map(String).join(" ")
            }));
          }
          if (line.text && line.text !== visible) {
            lineEl.title = "raw: " + String(line.text);
          }
          pageBox.appendChild(lineEl);
        });
        dialog.appendChild(pageBox);
      });
      if (choice.present) {
        var optsRow = el("div", {className: "visual-choice-options"});
        var options = Array.isArray(choice.options) ? choice.options : ["Yes", "No"];
        options.forEach(function (opt) {
          optsRow.appendChild(el("span", {
            className: "visual-choice-option",
            text: String(opt)
          }));
        });
        dialog.appendChild(optsRow);
      }
    }
    frame.appendChild(dialog);
    if (avatarPx > 0) {
      var slot = el("div", {
        className: "visual-avatar-slot",
        text: "头像空间\n" + avatarPx + "px"
      });
      slot.style.whiteSpace = "pre-wrap";
      frame.appendChild(slot);
    }
    return frame;
  }

  function visualErrorSnippet(raw, error) {
    var wrap = el("div", {className: "hint"});
    var text = String(raw === null || raw === undefined ? "" : raw);
    var offset = Number(error && error.offset);
    var seq = error && error.sequence !== undefined && error.sequence !== null
      ? String(error.sequence) : "";
    if (!isFinite(offset) || offset < 0 || offset > text.length || !text) {
      wrap.textContent = "（无法截取周边片段：offset 超出 raw 长度）";
      return wrap;
    }
    var markLen = Math.max(1, seq.length);
    var start = Math.max(0, offset - 12);
    var end = Math.min(text.length, offset + markLen + 14);
    wrap.appendChild(el("span", {text: "周边片段："}));
    wrap.appendChild(el("span", {
      text: (start > 0 ? "…" : "") + text.slice(start, offset)
    }));
    wrap.appendChild(el("mark", {
      text: text.slice(offset, Math.min(text.length, offset + markLen)) ||
        seq || text.charAt(offset)
    }));
    wrap.appendChild(el("span", {
      text: text.slice(Math.min(text.length, offset + markLen), end) +
        (end < text.length ? "…" : "")
    }));
    return wrap;
  }

  function renderTextFieldBlock(host, entry, data, activeKey) {
    var preview = entry.preview || {};
    var box = preview.box && typeof preview.box === "object"
      ? preview.box : {};
    var choice = preview.choice && typeof preview.choice === "object"
      ? preview.choice : {};
    var identity = preview.preview_identity &&
      typeof preview.preview_identity === "object"
      ? preview.preview_identity : {};
    var pages = Array.isArray(preview.pages) ? preview.pages : [];
    var fieldKey = visualPreviewKey(entry.npc, entry.field);
    var card = el("div", {
      className: "visual-dialog-card" + (fieldKey === activeKey
        ? " visual-active-preview" : ""),
      attrs: {
        "data-text-preview-key": fieldKey,
        "data-npc": entry.npc,
        "data-field": entry.field
      }
    });
    var header = el("div", {className: "visual-dialog-header"});
    header.appendChild(el("div", {
      className: "visual-dialog-title",
      text: "NPC " + entry.npc + " · 字段 " + entry.field
    }));
    var badges = el("div", {className: "button-row visual-inline-buttons"});
    badges.appendChild(visualStatusBadgeNode("info",
      "页 " + pages.length));
    var overflowCount = 0;
    var missingList = [];
    var missingChecked = false;
    pages.forEach(function (page) {
      (Array.isArray(page && page.lines) ? page.lines : []).forEach(function (line) {
        if (line && line.overflow) {
          overflowCount += 1;
        }
        if (line && Array.isArray(line.missing_glyphs)) {
          missingChecked = true;
          line.missing_glyphs.forEach(function (ch) {
            if (missingList.indexOf(String(ch)) < 0) {
              missingList.push(String(ch));
            }
          });
        }
      });
    });
    badges.appendChild(visualStatusBadgeNode(
      overflowCount ? "extra" : "ok",
      "溢出 " + overflowCount + " 行"));
    var errorCount = Array.isArray(preview.errors) ? preview.errors.length : 0;
    badges.appendChild(visualStatusBadgeNode(
      errorCount ? "error" : "ok", "错误 " + errorCount + " 个"));
    if (choice.present) {
      badges.appendChild(visualStatusBadgeNode(
        choice.valid ? "ok" : "error",
        "\\C 选择 " + (choice.valid ? "有效" : "无效")));
    }
    var selectBtn = el("button", {
      type: "button",
      className: "small-button secondary visual-preview-select",
      text: fieldKey === activeKey ? "当前导出预览" : "设为导出预览",
      attrs: {"aria-pressed": fieldKey === activeKey ? "true" : "false"}
    });
    selectBtn.addEventListener("click", function () {
      state.visual.text.activePreview = {
        npc: entry.npc,
        field: entry.field,
        preview: preview
      };
      applyTextActivePreview();
    });
    badges.appendChild(selectBtn);
    header.appendChild(badges);
    card.appendChild(header);

    card.appendChild(visualDialogBox(entry));

    var metaLine = "box: width_px=" +
      String(box.width_px !== undefined ? box.width_px : 285) +
      " · line_height=" + String(box.line_height !== undefined ? box.line_height : "—") +
      " · page_count=" + String(box.page_count !== undefined
        ? box.page_count : pages.length) +
      " · max_lines_choice=" + String(box.max_lines_choice !== undefined
        ? box.max_lines_choice : 3) +
      " · avatar_reserved_px=" + String(choice.avatar_reserved_px !== undefined
        ? choice.avatar_reserved_px : (box.avatar_reserved_px || 0));
    card.appendChild(el("p", {className: "visual-dialog-meta", text: metaLine}));

    if (choice.present) {
      var choiceText = "\\C 选择框：present=true · " +
        (choice.valid ? "✓ 有效" : "✗ 无效") +
        " · line_count=" + String(choice.line_count !== undefined
          ? choice.line_count : "—") +
        " · options=" + (Array.isArray(choice.options)
          ? choice.options.join(" / ") : "Yes / No");
      if (choice.options_row && typeof choice.options_row === "object") {
        choiceText += " · options_row: line_index=" +
          String(choice.options_row.line_index !== undefined
            ? choice.options_row.line_index : "—") +
          " spacing_px=" + String(choice.options_row.spacing_px !== undefined
            ? choice.options_row.spacing_px : "—") +
          " width_px=" + String(choice.options_row.width_px !== undefined
            ? choice.options_row.width_px : "—") +
          " items=" + (Array.isArray(choice.options_row.items)
            ? choice.options_row.items.map(function (item) {
              return String(item.label) + "(" + String(item.x_px) + "," +
                String(item.y_px) + ")";
            }).join(" ") : "—");
      }
      card.appendChild(el("div", {
        className: "visual-choice-note",
        text: choiceText
      }));
    }
    if (missingChecked) {
      card.appendChild(el("p", {
        className: "hint",
        text: missingList.length
          ? "□ 缺字形（missing_glyphs）：" + missingList.join(" ")
          : "✓ 字形覆盖：未发现 missing_glyphs"
      }));
    } else if (data.glyph_chars_provided === false &&
        data.font === "typer31_cjk") {
      card.appendChild(el("p", {
        className: "hint",
        text: "字形校验：未提供 glyph_chars，CJK 缺字形未校验（missing_glyphs=null）。"
      }));
    }
    var identityText = "定义身份 preview_identity：schema=" +
      String(identity.schema || "—") + " · patch_id=" +
      String(identity.patch_id || "—") + " · npc=" +
      String(identity.npc !== undefined ? identity.npc : entry.npc) +
      " · field=" + String(identity.text_field !== undefined
        ? identity.text_field : entry.field) +
      " · language=" + String(identity.language || data.language || "—") +
      " · font=" + String(identity.font || data.font || "—") +
      " · line_width=" + String(identity.line_width !== undefined
        ? identity.line_width : data.line_width) +
      " · defn_sha256=" + String(identity.defn_sha256 ||
        (viewInputSha(data) || "—"));
    var identityP = el("p", {
      className: "visual-dialog-meta",
      text: identityText
    });
    if (identity.defn_sha256) {
      identityP.title = String(identity.defn_sha256);
    }
    card.appendChild(identityP);
    card.appendChild(el("p", {
      className: "hint",
      text: "分页/换行：& 为换行，/ 翻页，/%% 末页终止；可见文本已去除控制序列，溢出与缺字以文字徽标标注，不只靠颜色。"
    }));

    var controls = Array.isArray(preview.controls) ? preview.controls : [];
    var ctrlWrap = el("div");
    ctrlWrap.appendChild(el("h5", {
      text: "控制序列（控制序列总数 " + controls.length + "）"
    }));
    if (!controls.length) {
      ctrlWrap.appendChild(el("p", {className: "hint", text: "无控制序列。"}));
    } else {
      var ctrlTableWrap = el("div", {className: "visual-table-wrap"});
      var ctrlTable = el("table", {
        className: "data-table visual-controls-table"
      });
      var cHead = el("thead");
      var cHeadRow = el("tr");
      ["offset", "sequence", "kind", "meaning"].forEach(function (name) {
        cHeadRow.appendChild(el("th", {attrs: {scope: "col"}, text: name}));
      });
      cHead.appendChild(cHeadRow);
      ctrlTable.appendChild(cHead);
      var cBody = el("tbody");
      controls.forEach(function (ctrl) {
        if (!ctrl || typeof ctrl !== "object") {
          return;
        }
        var row = el("tr");
        row.appendChild(el("td", {text: String(ctrl.offset)}));
        row.appendChild(el("td", {text: String(ctrl.sequence || "")}));
        row.appendChild(el("td", {text: String(ctrl.kind || "")}));
        row.appendChild(el("td", {text: String(ctrl.meaning || "")}));
        cBody.appendChild(row);
      });
      ctrlTable.appendChild(cBody);
      ctrlTableWrap.appendChild(ctrlTable);
      ctrlWrap.appendChild(ctrlTableWrap);
    }
    card.appendChild(ctrlWrap);

    card.appendChild(el("h5", {text: "展开文本（expanded）"}));
    card.appendChild(el("pre", {
      className: "code-block",
      text: preview.expanded !== undefined && preview.expanded !== null
        ? String(preview.expanded) : String(preview.raw || "")
    }));

    var errors = Array.isArray(preview.errors) ? preview.errors : [];
    var errWrap = el("div");
    errWrap.appendChild(el("h5", {
      text: "错误（" + errors.length + "）与具体字符位置"
    }));
    if (!errors.length) {
      errWrap.appendChild(el("p", {className: "hint", text: "✓ 未发现错误。"}));
    } else {
      errors.forEach(function (err) {
        if (!err || typeof err !== "object") {
          return;
        }
        var item = el("div", {className: "visual-error-item"});
        item.appendChild(el("strong", {
          text: "✗ offset=" + String(err.offset) + " · sequence=\"" +
            String(err.sequence || "") + "\""
        }));
        item.appendChild(el("p", {text: String(err.message || "")}));
        item.appendChild(visualErrorSnippet(preview.raw || "", err));
        errWrap.appendChild(item);
      });
    }
    card.appendChild(errWrap);
    host.appendChild(card);
  }

  function viewInputSha(data) {
    /* 仅从当前 lastView 读取 input.defn_sha256（无模型内容写入偏好） */
    var v = state.visual && state.visual.lastView;
    if (v && v.input && v.input.defn_sha256) {
      return String(v.input.defn_sha256);
    }
    return "";
  }

  function visualBuildWrapBlock(buildWrap, label) {
    if (!buildWrap || typeof buildWrap !== "object" ||
        Array.isArray(buildWrap)) {
      return null;
    }
    var box = el("div", {className: "visual-build-wrap"});
    box.appendChild(el("h5", {
      text: "B03 折行模拟" + (label ? " · " + label : "")
    }));
    var summary = [
      "applied=" + visualSummarizeValue(buildWrap.applied, 20),
      "mode=" + visualSummarizeValue(buildWrap.mode, 80),
      "line_width=" + visualSummarizeValue(buildWrap.line_width, 20),
      "overflow_lines=" + visualSummarizeValue(buildWrap.overflow_lines, 20),
      "changed=" + visualSummarizeValue(buildWrap.changed, 160)
    ].join(" · ");
    box.appendChild(el("p", {
      className: "visual-summary-line",
      text: summary
    }));
    if (buildWrap.note !== undefined && buildWrap.note !== null &&
        String(buildWrap.note) !== "") {
      box.appendChild(el("p", {
        className: "hint",
        text: "note：" + String(buildWrap.note)
      }));
    }
    var pages = Array.isArray(buildWrap.pages) ? buildWrap.pages : [];
    pages.forEach(function (page, pageIndex) {
      if (!page || typeof page !== "object") {
        return;
      }
      var pageBox = el("div", {className: "visual-build-wrap-page"});
      pageBox.appendChild(el("span", {
        className: "hint",
        text: "第 " + (pageIndex + 1) + " 页" +
          (page.terminator !== undefined && page.terminator !== null
            ? " · terminator=" + String(page.terminator) : "")
      }));
      var lines = Array.isArray(page.lines) ? page.lines : [];
      var texts = lines.map(function (line) {
        if (line && typeof line === "object") {
          var visible = line.visible_text !== undefined &&
            line.visible_text !== null
            ? String(line.visible_text)
            : (line.text !== undefined && line.text !== null
              ? String(line.text) : "");
          var marker = line.overflow ? "⚠ " : "";
          if (Array.isArray(line.missing_glyphs) &&
              line.missing_glyphs.length) {
            marker += "□ ";
          }
          return marker + visible;
        }
        return line === null || line === undefined ? "" : String(line);
      });
      pageBox.appendChild(el("pre", {
        className: "code-block",
        text: texts.join("\n")
      }));
      box.appendChild(pageBox);
    });
    return box;
  }

  function visualTextModelExtras(container, data, entries, spec) {
    spec = spec && typeof spec === "object" ? spec : {};
    var cameraKey = spec.camera || "camera_model";
    var signatureKey = spec.signature || "empty_box_signature";
    var wrapKey = spec.wrap || "build_wrap";
    var camera = data[cameraKey] && typeof data[cameraKey] === "object"
      ? data[cameraKey] : null;
    var signature = data[signatureKey] &&
      typeof data[signatureKey] === "object"
      ? data[signatureKey] : null;
    var wrapEntries = [];
    if (data[wrapKey] && typeof data[wrapKey] === "object") {
      wrapEntries.push({label: "视图级", wrap: data[wrapKey]});
    }
    (Array.isArray(entries) ? entries : []).forEach(function (entry) {
      if (!entry || !entry.preview || typeof entry.preview !== "object") {
        return;
      }
      var wrap = entry.preview[wrapKey];
      if (!wrap && entry.preview.box && typeof entry.preview.box === "object") {
        wrap = entry.preview.box[wrapKey];
      }
      if (wrap && typeof wrap === "object") {
        wrapEntries.push({
          label: String(entry.npc) + "." + String(entry.field),
          wrap: wrap
        });
      }
    });
    if (!camera && !signature && !wrapEntries.length) {
      return;
    }
    var cameraFields = Array.isArray(spec.cameraFields) && spec.cameraFields.length
      ? spec.cameraFields
      : ["text_anchor", "box_anchor", "top_box_offset_y",
        "bottom_box_offset_y", "heart_rule"];
    var signatureFields = Array.isArray(spec.signatureFields) &&
      spec.signatureFields.length
      ? spec.signatureFields
      : ["name", "condition", "relative_offset_formula",
        "relative_offset_px", "historical_reference", "note"];
    var wrapFields = Array.isArray(spec.wrapFields) && spec.wrapFields.length
      ? spec.wrapFields
      : ["applied", "mode", "line_width", "overflow_lines", "changed", "note"];
    var card = el("div", {
      className: spec.cardClass || "visual-subcard visual-text-model-card"
    });
    card.appendChild(el("h3", {
      text: "相机模型、历史空框签名与 B03 折行模拟"
    }));
    if (camera) {
      card.appendChild(el("h4", {text: "相机模型（camera_model）"}));
      var cameraList = el("ul", {className: "visual-kv-list"});
      cameraFields.forEach(function (key) {
        var raw = camera[key];
        var li = el("li");
        li.appendChild(el("span", {
          className: "visual-kv-key",
          text: key + "："
        }));
        li.appendChild(el("span", {
          text: raw === undefined || raw === null
            ? "—" : visualSummarizeValue(raw, 200)
        }));
        cameraList.appendChild(li);
      });
      card.appendChild(cameraList);
    }
    if (signature) {
      card.appendChild(el("h4", {text: "历史空框签名（empty_box_signature）"}));
      var sigList = el("ul", {className: "visual-kv-list"});
      signatureFields.forEach(function (key) {
        var raw = signature[key];
        var li = el("li");
        li.appendChild(el("span", {
          className: "visual-kv-key",
          text: key + "："
        }));
        li.appendChild(el("span", {
          text: raw === undefined || raw === null
            ? "—" : visualSummarizeValue(raw, 200)
        }));
        sigList.appendChild(li);
      });
      card.appendChild(sigList);
    }
    wrapEntries.forEach(function (item) {
      var wrapBox = visualBuildWrapBlock(item.wrap, item.label);
      if (wrapBox) {
        card.appendChild(wrapBox);
      }
    });
    container.appendChild(card);
  }

  function renderTextView(container, view, data) {
    var entries = visualTextEntries(data);
    var summary = "language=" + String(data.language || "—") +
      " · font=" + String(data.font || "—") +
      " · line_width=" + String(data.line_width !== undefined
        ? data.line_width : "—") +
      " · line_height=" + String(data.line_height !== undefined
        ? data.line_height : "—") +
      " · npc=" + entries.length + " 字段 " +
      (Array.isArray(data.npc_order) ? data.npc_order.join("、") : "—") +
      " · glyph_chars_provided=" + String(!!data.glyph_chars_provided);
    container.appendChild(el("p", {className: "visual-summary-line", text: summary}));
    var overview = data.overview && typeof data.overview === "object"
      ? data.overview : {};
    var overviewRow = el("div", {className: "button-row"});
    overviewRow.appendChild(visualStatusBadgeNode(
      overview.overflow_lines ? "extra" : "ok",
      "⚠ 溢出 " + String(overview.overflow_lines || 0) + " 行"));
    overviewRow.appendChild(visualStatusBadgeNode(
      overview.error_count ? "error" : "ok",
      "✗ 错误 " + String(overview.error_count || 0) + " 个"));
    if (Array.isArray(overview.choice_invalid) && overview.choice_invalid.length) {
      overviewRow.appendChild(visualStatusBadgeNode("error",
        "✗ 选择无效 " + overview.choice_invalid.join("、")));
    } else {
      overviewRow.appendChild(visualStatusBadgeNode("ok",
        "✓ 选择框有效"));
    }
    overviewRow.appendChild(el("span", {
      className: "hint",
      text: "D03.16/17/18/19：预览与定义身份随请求参数变化，重切语言/字体/行宽会重新请求比较。"
    }));
    container.appendChild(overviewRow);
    var hasPreviewWrap = entries.some(function (entry) {
      var preview = entry && entry.preview;
      return !!(preview && (preview.build_wrap ||
        (preview.box && preview.box.build_wrap)));
    });
    if (data.camera_model !== undefined ||
        data.empty_box_signature !== undefined ||
        data.build_wrap !== undefined || hasPreviewWrap) {
      visualTextModelExtras(container, data, entries, {
        cardClass: "visual-subcard visual-text-model-card",
        camera: "camera_model",
        cameraFields: ["text_anchor", "box_anchor", "top_box_offset_y",
          "bottom_box_offset_y", "heart_rule"],
        signature: "empty_box_signature",
        signatureFields: ["name", "condition", "relative_offset_formula",
          "relative_offset_px", "historical_reference", "note"],
        wrap: "build_wrap",
        wrapFields: ["applied", "mode", "line_width", "overflow_lines",
          "changed", "note"]
      });
    }
    if (!entries.length) {
      container.appendChild(el("div", {
        className: "visual-empty",
        text: "text 视图没有返回任何 NPC 预览字段。"
      }));
      state.visual.text.activePreview = null;
      visualUpdateTextExportHint();
      return;
    }
    var active = state.visual.text.activePreview;
    var activeExists = false;
    if (active && entries.some(function (entry) {
      return entry.npc === active.npc && entry.field === active.field;
    })) {
      var found = entries.filter(function (entry) {
        return entry.npc === active.npc && entry.field === active.field;
      })[0];
      if (found) {
        activeExists = true;
        state.visual.text.activePreview = {
          npc: found.npc,
          field: found.field,
          preview: found.preview
        };
      }
    }
    if (!activeExists) {
      var preferred = entries.filter(function (entry) {
        return entry.field === state.visual.text.previewField;
      })[0] || entries[0];
      state.visual.text.activePreview = {
        npc: preferred.npc,
        field: preferred.field,
        preview: preferred.preview
      };
    }
    var activeKey = visualActivePreviewKey();
    entries.forEach(function (entry) {
      renderTextFieldBlock(container, entry, data, activeKey);
    });
    applyTextActivePreview();
  }

  /* ------------------------------------------------------------------ *
   * diff 视图：五类资源、expected 对比、A/B 并排、证据缺口与双向 links
   * ------------------------------------------------------------------ */

  var VISUAL_DIFF_CATEGORY_ORDER = ["rooms", "instances", "text", "script", "fonts"];
  var VISUAL_DIFF_CATEGORY_LABELS = {
    rooms: "房间（rooms）",
    instances: "实例（instances）",
    text: "文本（text / strings）",
    script: "脚本/代码（script）",
    fonts: "字体（fonts）"
  };

  function diffCategoryEntries(data) {
    var order = VISUAL_DIFF_CATEGORY_ORDER.slice();
    var cats = data && data.categories;
    if (cats && typeof cats === "object" && !Array.isArray(cats)) {
      Object.keys(cats).forEach(function (key) {
        if (order.indexOf(key) < 0) {
          order.push(key);
        }
      });
    }
    var out = [];
    order.forEach(function (cat) {
      var entry = null;
      if (Array.isArray(cats)) {
        entry = cats.filter(function (item) {
          return item && String(item.category || item.cat || "") === cat;
        })[0] || null;
      } else if (cats && typeof cats === "object") {
        entry = cats[cat] || null;
      }
      if (!entry || typeof entry !== "object") {
        return;
      }
      out.push({
        category: cat,
        label: VISUAL_DIFF_CATEGORY_LABELS[cat] || cat,
        items: Array.isArray(entry.items) ? entry.items : [],
        counts: entry.counts && typeof entry.counts === "object"
          ? entry.counts : {}
      });
    });
    return out;
  }

  function diffCollectItems(data) {
    var items = [];
    diffCategoryEntries(data).forEach(function (cat) {
      cat.items.forEach(function (item) {
        if (item && typeof item === "object") {
          var copy = item;
          copy._category = cat.category;
          items.push(copy);
        }
      });
    });
    return items;
  }

  function diffBuildLinks(data) {
    var links = data && data.links && typeof data.links === "object"
      ? data.links : {};
    var byRef = {};
    var byItem = {};
    var pairs = [];
    if (links.by_ref && typeof links.by_ref === "object") {
      Object.keys(links.by_ref).forEach(function (ref) {
        byRef[ref] = Array.isArray(links.by_ref[ref])
          ? links.by_ref[ref].map(String) : [];
      });
    }
    if (links.by_item && typeof links.by_item === "object") {
      Object.keys(links.by_item).forEach(function (iid) {
        byItem[iid] = Array.isArray(links.by_item[iid])
          ? links.by_item[iid].map(String) : [];
      });
    }
    if (Array.isArray(links.pairs)) {
      links.pairs.forEach(function (pair) {
        if (pair && typeof pair === "object" && pair.ref !== undefined &&
            pair.item !== undefined) {
          var ref = String(pair.ref);
          var item = String(pair.item);
          pairs.push({
            item: item,
            ref: ref,
            category: pair.category ? String(pair.category) : ""
          });
          if (!byRef[ref]) {
            byRef[ref] = [];
          }
          if (byRef[ref].indexOf(item) < 0) {
            byRef[ref].push(item);
          }
          if (!byItem[item]) {
            byItem[item] = [];
          }
          if (byItem[item].indexOf(ref) < 0) {
            byItem[item].push(ref);
          }
        }
      });
    }
    if (!pairs.length) {
      diffCollectItems(data).forEach(function (item) {
        var refs = Array.isArray(item.refs) ? item.refs
          : (item.ref ? [item.ref] : []);
        refs.forEach(function (ref) {
          var r = String(ref);
          var iid = String(item.id);
          pairs.push({item: iid, ref: r, category: item._category || ""});
          if (!byRef[r]) {
            byRef[r] = [];
          }
          if (byRef[r].indexOf(iid) < 0) {
            byRef[r].push(iid);
          }
          if (!byItem[iid]) {
            byItem[iid] = [];
          }
          if (byItem[iid].indexOf(r) < 0) {
            byItem[iid].push(r);
          }
        });
      });
    }
    return {byRef: byRef, byItem: byItem, pairs: pairs};
  }

  function diffResolveInitialHighlight(data, links) {
    var items = diffCollectItems(data);
    var saved = state.visual.highlight;
    var byId = {};
    items.forEach(function (item) {
      byId[String(item.id)] = item;
    });
    if (saved) {
      if (Object.prototype.hasOwnProperty.call(byId, saved)) {
        return {itemId: saved, ref: null};
      }
      var refs = {};
      items.forEach(function (item) {
        (Array.isArray(item.refs) ? item.refs : []).forEach(function (r) {
          refs[String(r)] = true;
        });
      });
      if (links.byRef && Object.prototype.hasOwnProperty.call(links.byRef, saved) ||
          Object.prototype.hasOwnProperty.call(refs, saved)) {
        return {itemId: null, ref: saved};
      }
    }
    return null;
  }

  function diffHighlightSets(data) {
    var links = diffBuildLinks(data);
    var items = diffCollectItems(data);
    var itemIds = {};
    var refs = {};
    var hl = state.visual.diff.highlight;
    if (!hl || typeof hl !== "object") {
      return {itemIds: itemIds, refs: refs, links: links, items: items};
    }
    if (hl.itemId) {
      var iid = String(hl.itemId);
      itemIds[iid] = true;
      (links.byItem[iid] || []).forEach(function (r) {
        refs[String(r)] = true;
      });
      items.forEach(function (item) {
        if (String(item.id) === iid) {
          (Array.isArray(item.refs) ? item.refs : []).forEach(function (r) {
            refs[String(r)] = true;
          });
        }
      });
    }
    if (hl.ref) {
      var ref = String(hl.ref);
      refs[ref] = true;
      (links.byRef[ref] || []).forEach(function (id) {
        itemIds[String(id)] = true;
      });
      items.forEach(function (item) {
        var itemRefs = Array.isArray(item.refs) ? item.refs
          : (item.ref ? [item.ref] : []);
        if (itemRefs.map(String).indexOf(ref) >= 0) {
          itemIds[String(item.id)] = true;
        }
      });
    }
    return {itemIds: itemIds, refs: refs, links: links, items: items};
  }

  function applyDiffHighlight(data) {
    var sets = diffHighlightSets(data);
    var itemIds = sets.itemIds;
    var refs = sets.refs;
    var rows = document.querySelectorAll(
      "#visualResult .visual-diff-item-row[data-diff-item-id]");
    Array.prototype.forEach.call(rows, function (row) {
      var iid = row.getAttribute("data-diff-item-id") || "";
      var rowRefs = (row.getAttribute("data-diff-refs") || "").split("|");
      var match = !!itemIds[iid];
      if (!match) {
        rowRefs.forEach(function (r) {
          if (r && refs[r]) {
            match = true;
          }
        });
      }
      if (match) {
        row.classList.add("visual-highlight");
      } else {
        row.classList.remove("visual-highlight");
      }
    });
    var refButtons = document.querySelectorAll("#visualResult [data-diff-ref]");
    Array.prototype.forEach.call(refButtons, function (btn) {
      var ref = btn.getAttribute("data-diff-ref") || "";
      var iid = btn.getAttribute("data-diff-item-id") || "";
      var match = !!refs[ref] || !!itemIds[iid];
      if (match) {
        btn.classList.add("visual-highlight");
      } else {
        btn.classList.remove("visual-highlight");
      }
    });
    var linkItems = document.querySelectorAll(
      "#visualResult [data-diff-link-item]");
    Array.prototype.forEach.call(linkItems, function (btn) {
      var iid = btn.getAttribute("data-diff-link-item") || "";
      if (itemIds[iid]) {
        btn.classList.add("visual-highlight");
      } else {
        btn.classList.remove("visual-highlight");
      }
    });
    var linkRefs = document.querySelectorAll(
      "#visualResult [data-diff-link-ref]");
    Array.prototype.forEach.call(linkRefs, function (btn) {
      var ref = btn.getAttribute("data-diff-link-ref") || "";
      if (refs[ref]) {
        btn.classList.add("visual-highlight");
      } else {
        btn.classList.remove("visual-highlight");
      }
    });
    var summary = byId("visualDiffHighlight");
    if (summary) {
      var idList = Object.keys(itemIds).sort();
      var refList = Object.keys(refs).sort();
      if (!idList.length && !refList.length) {
        summary.textContent = "点击资源项（定位定义）或 ref/资源（高亮联动两处）；高亮状态保存为偏好。";
      } else {
        summary.textContent = "当前高亮联动：资源项 [" +
          (idList.length ? idList.join("、") : "—") + "] ↔ 定位 refs [" +
          (refList.length ? refList.join("、") : "—") + "]";
      }
    }
  }

  function activateDiffItem(data, item, navigate) {
    state.visual.diff.highlight = {
      itemId: String(item.id),
      ref: null
    };
    state.visual.highlight = String(item.id);
    saveVisualPrefs();
    applyDiffHighlight(data);
    if (navigate) {
      var primary = null;
      if (Array.isArray(item.refs) && item.refs.length) {
        primary = item.refs[0];
      } else if (item.ref) {
        primary = item.ref;
      }
      if (primary) {
        locateDefinition(primary);
      } else {
        setVisualStatus("资源项 " + item.id +
          " 没有关联定义 ref（可查看关联列表）。", "warn");
      }
    }
  }

  function activateDiffRef(data, ref, navigate) {
    state.visual.diff.highlight = {
      itemId: null,
      ref: String(ref)
    };
    state.visual.highlight = String(ref);
    saveVisualPrefs();
    applyDiffHighlight(data);
    if (navigate) {
      locateDefinition(ref);
    }
  }

  function diffValueText(value, status, kind) {
    if (value === null || value === undefined) {
      if (kind === "expected" && status === "actual_only") {
        return "—（expected 缺失：证据缺口）";
      }
      if (kind === "actual" && status === "missing") {
        return "—（actual 缺失）";
      }
      return "—";
    }
    return visualSummarizeValue(value, 180);
  }

  function renderDiffCategory(container, catEntry, data) {
    var card = el("div", {className: "visual-subcard"});
    var head = el("div", {className: "visual-dialog-header"});
    head.appendChild(el("h3", {text: catEntry.label}));
    var badges = el("div", {className: "button-row visual-inline-buttons"});
    ["matched", "extra", "missing", "actual_only"].forEach(function (key) {
      var info = M.visualDiffStatus(key);
      var count = catEntry.counts[key] !== undefined
        ? catEntry.counts[key] : 0;
      badges.appendChild(visualStatusBadgeNode(key,
        info.glyph + " " + info.label + " " + count));
    });
    badges.appendChild(visualStatusBadgeNode("info",
      "总计 " + String(catEntry.counts.total !== undefined
        ? catEntry.counts.total : catEntry.items.length)));
    head.appendChild(badges);
    card.appendChild(head);
    if (!catEntry.items.length) {
      card.appendChild(el("p", {className: "hint", text: "该类别没有差异条目。"}));
      container.appendChild(card);
      return;
    }
    var wrap = el("div", {className: "visual-table-wrap"});
    var table = el("table", {className: "data-table visual-diff-table"});
    var thead = el("thead");
    var headRow = el("tr");
    ["状态", "资源 id / 动作", "expected 摘要", "actual 摘要", "refs / 定位"]
      .forEach(function (name) {
        headRow.appendChild(el("th", {attrs: {scope: "col"}, text: name}));
      });
    thead.appendChild(headRow);
    table.appendChild(thead);
    var tbody = el("tbody");
    catEntry.items.forEach(function (item) {
      if (!item || typeof item !== "object") {
        return;
      }
      var status = String(item.status || "actual_only");
      var refs = Array.isArray(item.refs) ? item.refs.slice()
        : (item.ref ? [item.ref] : []);
      var tr = el("tr", {
        className: "visual-diff-item-row",
        attrs: {
          "data-diff-item-id": String(item.id),
          "data-diff-status": status,
          "data-diff-refs": refs.join("|")
        }
      });
      var statusCell = el("td");
      var info = M.visualDiffStatus(status);
      statusCell.appendChild(visualStatusBadgeNode(status, info.text));
      tr.appendChild(statusCell);
      var idCell = el("td");
      var idBtn = el("button", {
        type: "button",
        className: "link-button visual-diff-item-button",
        text: (item.action ? String(item.action) + " · " : "") +
          visualTruncate(String(item.id), 46),
        title: String(item.id)
      });
      idBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        activateDiffItem(data, item, true);
      });
      idCell.appendChild(idBtn);
      tr.appendChild(idCell);
      var expCell = el("td", {
        className: "visual-diff-summary-cell",
        text: diffValueText(item.expected, status, "expected")
      });
      if (item.expected !== null && item.expected !== undefined) {
        expCell.title = visualSummarizeValue(item.expected, 1500);
      }
      tr.appendChild(expCell);
      var actCell = el("td", {
        className: "visual-diff-summary-cell",
        text: diffValueText(item.actual, status, "actual")
      });
      if (item.actual !== null && item.actual !== undefined) {
        actCell.title = visualSummarizeValue(item.actual, 1500);
      }
      tr.appendChild(actCell);
      var refsCell = el("td");
      if (!refs.length) {
        refsCell.textContent = "—";
      } else {
        refs.forEach(function (ref) {
          var refBtn = el("button", {
            type: "button",
            className: "visual-ref-button",
            text: "↗ " + String(ref),
            title: "高亮关联资源项与定位列表"
          });
          refBtn.setAttribute("data-diff-ref", String(ref));
          refBtn.setAttribute("data-diff-item-id", String(item.id));
          refBtn.addEventListener("click", function (ev) {
            ev.stopPropagation();
            activateDiffRef(data, ref, false);
          });
          refsCell.appendChild(refBtn);
          refsCell.appendChild(document.createTextNode(" "));
          var goBtn = el("button", {
            type: "button",
            className: "small-button secondary",
            text: "定位",
            attrs: {"aria-label": "定位定义 " + String(ref)}
          });
          goBtn.addEventListener("click", function (ev) {
            ev.stopPropagation();
            activateDiffRef(data, ref, true);
          });
          refsCell.appendChild(goBtn);
          refsCell.appendChild(document.createTextNode(" "));
        });
      }
      tr.appendChild(refsCell);
      tr.addEventListener("click", function (ev) {
        var tag = ev.target && ev.target.tagName
          ? String(ev.target.tagName).toUpperCase() : "";
        if (tag === "BUTTON" || tag === "A") {
          return;
        }
        activateDiffItem(data, item, true);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    card.appendChild(wrap);
    card.appendChild(el("p", {
      className: "hint",
      text: "点击资源项 id / 行 → locateDefinition(ref)；点击 ref 或下方关联按钮在两处互相高亮（D03.23）。"
    }));
    container.appendChild(card);
  }

  function renderDiffView(container, view, data) {
    var categories = diffCategoryEntries(data);
    var links = diffBuildLinks(data);
    state.visual.diff.highlight = diffResolveInitialHighlight(data, links);
    var totalItems = categories.reduce(function (sum, cat) {
      return sum + cat.items.length;
    }, 0);
    container.appendChild(el("p", {
      className: "visual-summary-line",
      text: "五类资源：类别 " + categories.length + " · 条目 " + totalItems +
        " · expected_present=" + String(!!data.expected_present) +
        " · 关联 pairs=" + links.pairs.length +
        (data.side_by_side ? " · 含 A/B 并排" : "")
    }));
    if (!categories.length) {
      container.appendChild(el("div", {
        className: "visual-empty",
        text: "diff 视图没有返回类别数据。"
      }));
      return;
    }
    categories.forEach(function (catEntry) {
      renderDiffCategory(container, catEntry, data);
    });

    if (data.side_by_side && typeof data.side_by_side === "object") {
      var side = data.side_by_side;
      var sideCard = el("div", {className: "visual-subcard"});
      sideCard.appendChild(el("h3", {text: "A/B 并排（side_by_side，D03.24/25）"}));
      var sideHead = el("p", {className: "visual-summary-line"});
      if (side.comparable === false) {
        sideHead.appendChild(visualStatusBadgeNode("error",
          "✗ 不可比较" + (side.reason ? "：" + String(side.reason) : "")));
      } else {
        sideHead.appendChild(visualStatusBadgeNode("ok", "✓ 可并排比较"));
        if (side.reason) {
          sideHead.appendChild(document.createTextNode(" " + String(side.reason)));
        }
      }
      sideCard.appendChild(sideHead);
      var sideWrap = el("div", {className: "visual-table-wrap"});
      var sideTable = el("table", {className: "data-table"});
      var sHead = el("thead");
      var sRow = el("tr");
      ["类别", "A 计数", "B 计数", "delta", "only_a", "only_b"]
        .forEach(function (name) {
          sRow.appendChild(el("th", {attrs: {scope: "col"}, text: name}));
        });
      sHead.appendChild(sRow);
      sideTable.appendChild(sHead);
      var sBody = el("tbody");
      VISUAL_DIFF_CATEGORY_ORDER.concat(Object.keys(
        side.counts && typeof side.counts === "object" ? side.counts : {}
      ).filter(function (k) {
        return VISUAL_DIFF_CATEGORY_ORDER.indexOf(k) < 0;
      })).forEach(function (cat) {
        var sc = side.counts && side.counts[cat];
        if (!sc) {
          return;
        }
        var onlyA = side.only_a && Array.isArray(side.only_a[cat])
          ? side.only_a[cat]
          : (side.resources && side.resources[cat] &&
            Array.isArray(side.resources[cat].only_a)
            ? side.resources[cat].only_a : []);
        var onlyB = side.only_b && Array.isArray(side.only_b[cat])
          ? side.only_b[cat]
          : (side.resources && side.resources[cat] &&
            Array.isArray(side.resources[cat].only_b)
            ? side.resources[cat].only_b : []);
        var row = el("tr");
        row.appendChild(el("td", {
          text: VISUAL_DIFF_CATEGORY_LABELS[cat] || cat
        }));
        row.appendChild(el("td", {text: String(sc.a !== undefined ? sc.a : "—")}));
        row.appendChild(el("td", {text: String(sc.b !== undefined ? sc.b : "—")}));
        row.appendChild(el("td", {
          text: (sc.delta > 0 ? "＋" : (sc.delta < 0 ? "－" : "")) +
            String(sc.delta !== undefined ? sc.delta : "—")
        }));
        row.appendChild(el("td", {
          className: "visual-diff-summary-cell",
          text: onlyA.length ? onlyA.map(String).join("、") : "—"
        }));
        row.appendChild(el("td", {
          className: "visual-diff-summary-cell",
          text: onlyB.length ? onlyB.map(String).join("、") : "—"
        }));
        sBody.appendChild(row);
      });
      sideTable.appendChild(sBody);
      sideWrap.appendChild(sideTable);
      sideCard.appendChild(sideWrap);
      if (side.comparable === false && Array.isArray(data.gaps)) {
        var mismatch = data.gaps.filter(function (g) {
          return g && (g.category === "side_by_side" ||
            g.kind === "sample_scope_mismatch");
        })[0];
        if (mismatch && mismatch.resample) {
          sideCard.appendChild(el("p", {
            className: "hint",
            text: "补采建议：" + String(mismatch.resample)
          }));
        }
      }
      container.appendChild(sideCard);
    }

    var gapsCard = el("div", {className: "visual-subcard"});
    gapsCard.appendChild(el("h3", {text: "证据缺口与补采说明（gaps，D03.25）"}));
    var gaps = Array.isArray(data.gaps) ? data.gaps : [];
    if (!gaps.length) {
      gapsCard.appendChild(el("p", {className: "hint", text: "无证据缺口（gaps 为空）。"}));
    } else {
      var glist = el("ul", {className: "visual-gap-list"});
      gaps.forEach(function (gap) {
        if (!gap || typeof gap !== "object") {
          return;
        }
        var li = el("li");
        li.appendChild(visualStatusBadgeNode("evidence_gap", "⚠ 证据缺口"));
        li.appendChild(document.createTextNode(
          " " + String(gap.category || "") + " · " +
          String(gap.kind || "") + "：" + String(gap.reason || "")));
        if (gap.resample) {
          li.appendChild(el("span", {
            className: "hint",
            text: " · 下一步补采：" + String(gap.resample)
          }));
        }
        glist.appendChild(li);
      });
      gapsCard.appendChild(glist);
    }
    container.appendChild(gapsCard);

    var convCard = el("div", {className: "visual-subcard"});
    convCard.appendChild(el("h3", {text: "异版本转换说明与 expected 状态（D03.32）"}));
    var convHead = el("div", {className: "button-row"});
    convHead.appendChild(visualStatusBadgeNode(
      data.expected_present ? "ok" : "actual_only",
      data.expected_present ? "expected 已提供" : "expected 缺失：actual_only 证据缺口"));
    convHead.appendChild(visualStatusBadgeNode(
      data.conversion_applied ? "info" : "ok",
      data.conversion_applied ? "已应用旧版兼容转换" : "无需转换"));
    convCard.appendChild(convHead);
    var conversions = Array.isArray(data.conversion) ? data.conversion : [];
    if (conversions.length) {
      var clist = el("ul", {className: "visual-conversion-list"});
      conversions.forEach(function (conv) {
        if (!conv || typeof conv !== "object") {
          return;
        }
        clist.appendChild(el("li", {
          text: "旧字段 " + String(conv.from || "?") + " → " +
            String(conv.to || "?") + "（" + String(conv.kind || "conversion") +
            (conv.source ? " · " + String(conv.source) : "") + "）"
        }));
      });
      convCard.appendChild(clist);
    } else {
      convCard.appendChild(el("p", {className: "hint", text: "无字段转换记录。"}));
    }
    if (Array.isArray(data.expected_adapter) && data.expected_adapter.length) {
      convCard.appendChild(el("p", {
        className: "hint",
        text: "expected 适配：" + data.expected_adapter.map(function (ad) {
          return visualSummarizeValue(ad, 100);
        }).join("；")
      }));
    }
    container.appendChild(convCard);

    var linkCard = el("div", {className: "visual-subcard visual-link-panel"});
    linkCard.appendChild(el("h3", {text: "关联与双向跳转（links：资源项 ↔ 计划/定义定位）"}));
    var highlightP = el("p", {
      id: "visualDiffHighlight",
      className: "hint",
      attrs: {"aria-live": "polite"}
    });
    linkCard.appendChild(highlightP);
    var refKeys = Object.keys(links.byRef).sort();
    if (!refKeys.length) {
      linkCard.appendChild(el("p", {
        className: "hint",
        text: "没有关联 pairs（可提供 links JSON 或 plan 以建立双向跳转）。"
      }));
    } else {
      var llist = el("ul", {className: "visual-node-list"});
      refKeys.forEach(function (ref) {
        var li = el("li");
        var refBtn = el("button", {
          type: "button",
          className: "visual-ref-button",
          text: "↗ " + ref
        });
        refBtn.setAttribute("data-diff-link-ref", ref);
        refBtn.addEventListener("click", function () {
          activateDiffRef(data, ref, false);
        });
        li.appendChild(refBtn);
        li.appendChild(document.createTextNode(" "));
        var locateBtn = el("button", {
          type: "button",
          className: "small-button secondary",
          text: "定位定义",
          attrs: {"aria-label": "定位定义 " + ref}
        });
        locateBtn.addEventListener("click", function () {
          activateDiffRef(data, ref, true);
        });
        li.appendChild(locateBtn);
        li.appendChild(document.createTextNode(" ↔ "));
        var itemIds = links.byRef[ref] || [];
        itemIds.forEach(function (iid) {
          var itemBtn = el("button", {
            type: "button",
            className: "visual-ref-button",
            text: String(iid)
          });
          itemBtn.setAttribute("data-diff-link-item", String(iid));
          itemBtn.addEventListener("click", function () {
            var item = diffCollectItems(data).filter(function (it) {
              return String(it.id) === String(iid);
            })[0] || {id: iid, refs: []};
            activateDiffItem(data, item, false);
          });
          li.appendChild(itemBtn);
          li.appendChild(document.createTextNode(" "));
        });
        llist.appendChild(li);
      });
      linkCard.appendChild(llist);
    }
    container.appendChild(linkCard);
    applyDiffHighlight(data);
  }

  /* ------------------------------------------------------------------ *
   * receipt 视图：build→apply→undo 阶段链、哈希连续性、备份点与命令
   * ------------------------------------------------------------------ */

  function visualHashChip(label, sha) {
    var item = el("li");
    item.appendChild(el("span", {text: label + "："}));
    if (sha === null || sha === undefined || String(sha).trim() === "") {
      item.appendChild(document.createTextNode("—"));
      return item;
    }
    var full = String(sha).trim();
    var code = el("code", {text: M.visualFormatSha(full, 12)});
    code.setAttribute("title", full);
    item.appendChild(code);
    return item;
  }

  function visualCopyCommand(text, label) {
    var status = byId("visualExportStatus");
    if (!text) {
      return;
    }
    copyText(String(text)).then(function () {
      if (status) {
        status.textContent = "已复制：" + (label || "命令") +
          "（" + String(text).length + " 字符；工作台不执行命令）。";
      }
    }).catch(function (err) {
      if (status) {
        status.textContent = "复制失败：" +
          (err && err.message ? err.message : String(err));
      }
    });
  }

  function renderReceiptStageCard(stage, data) {
    if (!stage || typeof stage !== "object") {
      return null;
    }
    var status = String(stage.status || "unknown").toLowerCase();
    var card = el("div", {
      className: "visual-stage-card status-" + status,
      attrs: {"data-stage": String(stage.stage || "")}
    });
    var header = el("div", {className: "visual-stage-header"});
    header.appendChild(el("span", {
      className: "visual-stage-title",
      text: M.visualStageLabel(stage.stage)
    }));
    header.appendChild(visualStatusBadgeNode(status,
      M.visualStatusLabel(status) + "（" + status + "）"));
    card.appendChild(header);
    card.appendChild(el("p", {
      className: "visual-summary-line",
      text: "receipt_schema=" + String(stage.receipt_schema || "—") +
        (stage.derived_from ? " · 派生来源 " + String(stage.derived_from) : "") +
        (stage.receipt_index !== undefined
          ? " · receipts[" + String(stage.receipt_index) + "]" : "")
    }));
    if (stage.paths && typeof stage.paths === "object") {
      var pathTexts = [];
      ["target", "product", "workspace", "undo_backup", "_path", "backup"]
        .forEach(function (key) {
          if (stage.paths[key]) {
            pathTexts.push(key + "=" + String(stage.paths[key]));
          }
        });
      if (pathTexts.length) {
        card.appendChild(el("p", {
          className: "hint",
          text: "路径（basename，已脱敏）：" + pathTexts.join(" · ")
        }));
      }
    }
    if (stage.backup && typeof stage.backup === "object") {
      card.appendChild(el("p", {
        className: "hint",
        text: "▣ 备份点：" + String(stage.backup.name || "—") +
          " · sha256 " + M.visualFormatSha(stage.backup.sha256 || "", 12) +
          (stage.backup.sha256 ? "（完整值见哈希链/标题）" : "")
      }));
    } else {
      card.appendChild(el("p", {
        className: "hint",
        text: "无备份点（backup/undo_backup 缺失时不伪造）。"
      }));
    }
    var hashes = stage.hashes && typeof stage.hashes === "object"
      ? stage.hashes : {};
    var hashKeys = Object.keys(hashes);
    if (hashKeys.length) {
      var hlist = el("ul", {className: "visual-hash-list"});
      hashKeys.forEach(function (key) {
        var li = el("li");
        li.appendChild(document.createTextNode(key + "："));
        var code = el("code", {text: M.visualFormatSha(hashes[key], 12)});
        code.title = String(hashes[key]);
        li.appendChild(code);
        hlist.appendChild(li);
      });
      card.appendChild(hlist);
    } else {
      card.appendChild(el("p", {className: "hint", text: "无哈希记录。"}));
    }
    var evidence = Array.isArray(stage.evidence) ? stage.evidence : [];
    if (evidence.length) {
      var evList = el("ul", {className: "visual-next-steps"});
      evidence.forEach(function (line) {
        evList.appendChild(el("li", {text: String(line)}));
      });
      card.appendChild(el("h5", {text: "证据（evidence）"}));
      card.appendChild(evList);
    }
    var warnings = Array.isArray(stage.warnings) ? stage.warnings : [];
    if (warnings.length) {
      var wlist = el("ul", {className: "warning-list"});
      warnings.forEach(function (warning) {
        wlist.appendChild(el("li", {text: "⚠ " + String(warning)}));
      });
      card.appendChild(el("h5", {text: "阶段警告"}));
      card.appendChild(wlist);
    }
    var nextSteps = Array.isArray(stage.next_steps) ? stage.next_steps : [];
    if (nextSteps.length) {
      card.appendChild(el("h5", {
        text: "下一步建议（只读提示 · 实际操作回前台 CLI，工作台不执行）"
      }));
      var nsList = el("ul", {className: "visual-next-steps"});
      nextSteps.forEach(function (step) {
        nsList.appendChild(el("li", {text: "ℹ " + String(step)}));
      });
      card.appendChild(nsList);
    }
    var commands = Array.isArray(stage.commands) ? stage.commands : [];
    if (commands.length) {
      card.appendChild(el("h5", {
        text: "占位命令（可复制；工作台不执行，实际回前台 CLI）"
      }));
      var cmdList = el("ul", {className: "visual-command-list"});
      commands.forEach(function (cmd, idx) {
        if (!cmd || typeof cmd !== "object") {
          return;
        }
        var li = el("li");
        var box = el("div", {className: "visual-command-item"});
        var cmdHead = el("div", {className: "button-row"});
        cmdHead.appendChild(el("strong", {
          text: String(cmd.label || ("命令 " + (idx + 1)))
        }));
        if (cmd.evidence_level) {
          cmdHead.appendChild(visualStatusBadgeNode("info",
            "证据等级 " + String(cmd.evidence_level)));
        }
        var copyBtn = el("button", {
          type: "button",
          className: "small-button secondary",
          text: "复制命令"
        });
        copyBtn.addEventListener("click", function () {
          visualCopyCommand(cmd.command, String(cmd.label || "命令"));
        });
        cmdHead.appendChild(copyBtn);
        box.appendChild(cmdHead);
        box.appendChild(el("code", {
          className: "visual-command-code",
          text: String(cmd.command || "—")
        }));
        if (cmd.report_hint) {
          box.appendChild(el("p", {
            className: "hint",
            text: "报告提示：" + String(cmd.report_hint)
          }));
        }
        li.appendChild(box);
        cmdList.appendChild(li);
      });
      card.appendChild(cmdList);
    }
    return card;
  }

  function renderReceiptView(container, view, data) {
    var stages = Array.isArray(data.stages) ? data.stages : [];
    var filter = data.filter !== undefined && data.filter !== null
      ? String(data.filter) : "all";
    container.appendChild(el("p", {
      className: "visual-summary-line",
      text: "阶段筛选 " + filter + " · 展示阶段 " + stages.length +
        " · 备份点 " + (Array.isArray(data.backup_points)
          ? data.backup_points.length : 0) +
        " · 哈希连续性问题 " +
        (Array.isArray(data.hash_chain && data.hash_chain.continuity)
          ? data.hash_chain.continuity.filter(function (c) {
            return c && c.ok === false;
          }).length : 0)
    }));
    container.appendChild(el("p", {
      className: "hint",
      text: "工作台只读解释回执链：不执行命令、不读取真实游戏/存档或磁盘备份；实际构建/应用/撤销请回前台 CLI。"
    }));
    var flowCard = el("div", {className: "visual-subcard"});
    flowCard.appendChild(el("h3", {text: "阶段流水（build → apply → undo）"}));
    if (!stages.length) {
      flowCard.appendChild(el("p", {className: "hint", text: "没有阶段数据。"}));
    } else {
      var flow = el("div", {className: "visual-stage-flow"});
      stages.forEach(function (stage, idx) {
        var card = renderReceiptStageCard(stage, data);
        if (card) {
          flow.appendChild(card);
        }
        if (idx < stages.length - 1) {
          flow.appendChild(el("span", {
            className: "visual-stage-arrow",
            text: "→",
            attrs: {"aria-hidden": "true"}
          }));
        }
      });
      flowCard.appendChild(flow);
    }
    container.appendChild(flowCard);

    var chainCard = el("div", {className: "visual-subcard"});
    chainCard.appendChild(el("h3", {text: "哈希链与备份点（hash_chain / backup_points）"}));
    var chain = data.hash_chain && typeof data.hash_chain === "object"
      ? data.hash_chain : {};
    var chainList = el("ul", {className: "visual-hash-list"});
    chainList.appendChild(visualHashChip("baseline", chain.baseline));
    chainList.appendChild(visualHashChip("before", chain.before));
    chainList.appendChild(visualHashChip("after", chain.after));
    chainList.appendChild(visualHashChip("product", chain.product));
    chainList.appendChild(visualHashChip("undo_after", chain.undo_after));
    chainCard.appendChild(chainList);
    if (chain.values && typeof chain.values === "object") {
      var fullDetails = el("details", {className: "visual-hash-full"});
      fullDetails.appendChild(el("summary", {text: "展开完整哈希值（按阶段）"}));
      Object.keys(chain.values).forEach(function (stageName) {
        var vals = chain.values[stageName];
        if (!vals || typeof vals !== "object") {
          return;
        }
        var box = el("div", {className: "visual-domain-box"});
        box.appendChild(el("h5", {text: M.visualStageLabel(stageName)}));
        var ul = el("ul", {className: "visual-hash-list"});
        Object.keys(vals).sort().forEach(function (key) {
          ul.appendChild(visualHashChip(key, vals[key]));
        });
        box.appendChild(ul);
        fullDetails.appendChild(box);
      });
      chainCard.appendChild(fullDetails);
    }
    var continuity = Array.isArray(data.continuity) ? data.continuity
      : (Array.isArray(chain.continuity) ? chain.continuity : []);
    chainCard.appendChild(el("h5", {
      text: "哈希连续性核对（continuity，共 " + continuity.length + " 项）"
    }));
    if (!continuity.length) {
      chainCard.appendChild(el("p", {className: "hint", text: "无连续性检查记录。"}));
    } else {
      var cList = el("ul", {className: "visual-continuity-list"});
      continuity.forEach(function (check) {
        if (!check || typeof check !== "object") {
          return;
        }
        var li = el("li");
        li.appendChild(visualStatusBadgeNode(
          check.ok ? "ok" : "error",
          check.ok ? "✓ 一致性通过" : "✗ 不一致/不可核对"));
        li.appendChild(document.createTextNode(" " +
          String(check.check || "check") + "：" + String(check.detail || "")));
        cList.appendChild(li);
      });
      chainCard.appendChild(cList);
    }
    var backups = Array.isArray(data.backup_points)
      ? data.backup_points
      : (Array.isArray(chain.backup_points) ? chain.backup_points : []);
    chainCard.appendChild(el("h5", {
      text: "备份点（basename + sha256，已脱敏；共 " + backups.length + " 个）"
    }));
    if (!backups.length) {
      chainCard.appendChild(el("p", {
        className: "hint",
        text: "没有可用备份点（回执缺 backup / undo_backup 字段时不伪造）。"
      }));
    } else {
      var bList = el("ul", {className: "visual-backup-list"});
      backups.forEach(function (bp) {
        if (!bp || typeof bp !== "object") {
          return;
        }
        var li = el("li");
        li.appendChild(el("span", {
          text: "▣ " + String(bp.name || "—") + " · "
        }));
        var code = el("code", {
          className: "visual-hash-chip",
          text: M.visualFormatSha(bp.sha256 || "", 12)
        });
        if (bp.sha256) {
          code.title = String(bp.sha256);
        }
        li.appendChild(code);
        if (bp.source) {
          li.appendChild(el("span", {
            className: "hint",
            text: " · 来源 " + String(bp.source)
          }));
        }
        bList.appendChild(li);
      });
      chainCard.appendChild(bList);
    }
    container.appendChild(chainCard);

    var conversion = Array.isArray(data.conversion) ? data.conversion : [];
    if (conversion.length || (Array.isArray(data.unknown_receipts) &&
        data.unknown_receipts.length)) {
      var convCard = el("div", {className: "visual-subcard"});
      convCard.appendChild(el("h3", {text: "回执转换与无法归类项"}));
      if (conversion.length) {
        var ul = el("ul", {className: "visual-conversion-list"});
        conversion.forEach(function (conv) {
          if (!conv || typeof conv !== "object") {
            return;
          }
          ul.appendChild(el("li", {
            text: "旧字段 " + String(conv.from || "?") + " → " +
              String(conv.to || "?") + "（" + String(conv.kind || "conversion") +
              (conv.source ? " · " + String(conv.source) : "") + "）"
          }));
        });
        convCard.appendChild(ul);
      }
      if (Array.isArray(data.unknown_receipts) && data.unknown_receipts.length) {
        convCard.appendChild(el("p", {
          className: "hint",
          text: "无法归类阶段的回执索引：" +
            data.unknown_receipts.join(", ")
        }));
      }
      container.appendChild(convCard);
    }
    if (Array.isArray(data.notes) && data.notes.length) {
      var notesCard = el("div", {className: "visual-subcard"});
      notesCard.appendChild(el("h3", {text: "只读说明"}));
      var notesList = el("ul", {className: "visual-next-steps"});
      data.notes.forEach(function (note) {
        notesList.appendChild(el("li", {text: String(note)}));
      });
      notesCard.appendChild(notesList);
      container.appendChild(notesCard);
    }
  }

  /* ------------------------------------------------------------------ *
   * 可视推演事件绑定、文件读取与导出（D03.16–20 / 33–35 / 39–40）
   * ------------------------------------------------------------------ */

  function visualSetParseError(id, message) {
    var node = byId(id);
    if (!node) {
      return;
    }
    node.textContent = message ? String(message) : "";
  }

  function visualSetExportStatus(message) {
    var node = byId("visualExportStatus");
    if (node) {
      node.textContent = message ? String(message) : "";
    }
  }

  function visualOn(id, eventName, handler) {
    var node = byId(id);
    if (node) {
      node.addEventListener(eventName, handler);
    }
  }

  function visualReadPngFile(file) {
    return new Promise(function (resolve, reject) {
      if (!file) {
        reject(new Error("未选择 PNG 文件"));
        return;
      }
      var name = String(file.name || "");
      var lower = name.toLowerCase();
      if (file.type && file.type !== "image/png") {
        reject(new Error("仅支持 PNG 底图（当前类型 " + String(file.type) + "）"));
        return;
      }
      if (lower && lower.slice(-4) !== ".png" && !file.type) {
        reject(new Error("仅支持 .png 底图文件"));
        return;
      }
      var reader = new FileReader();
      reader.onload = function () {
        var text = String(reader.result || "");
        var match = /^data:image\/png;base64,(.*)$/i.exec(text);
        if (!match) {
          reject(new Error("文件不是有效的 PNG data URL"));
          return;
        }
        var encoded = match[1].replace(/\s+/g, "");
        if (!/^[A-Za-z0-9+/=]+$/.test(encoded)) {
          reject(new Error("PNG base64 文本含非法字符"));
          return;
        }
        var approx = Math.floor(encoded.length * 3 / 4);
        if (approx > 1024 * 1024) {
          reject(new Error("PNG 超过 1MB 上限（约 " + approx + " 字节）"));
          return;
        }
        resolve({name: name || "base_map.png", base64: encoded});
      };
      reader.onerror = function () {
        reject(new Error("读取 PNG 文件失败"));
      };
      reader.readAsDataURL(file);
    });
  }

  function visualAddSessionEvent(event, label) {
    state.visual.session.trace.push(event);
    renderSessionTraceList();
    markVisualDirty("已添加 " + String(label) + " 事件：点击「从当前 trace 步进」或刷新。");
  }

  function visualLoadDiffFile(file) {
    if (!file) {
      return;
    }
    readFileText(file).then(function (text) {
      state.visual.diff.structuredText = text;
      visualSetControlValue(byId("visualStructuredInput"), text);
      visualSetParseError("visualDiffParseError", "");
      markVisualDirty("已读取 structured 文件：" + String(file.name || "structured.json") +
        "，点击刷新生成 diff 视图。");
    }).catch(function (err) {
      visualSetParseError("visualDiffParseError",
        "读取 structured 文件失败：" +
        (err && err.message ? err.message : String(err)));
    });
  }

  function visualLoadReceiptFiles(fileList) {
    var files = Array.prototype.slice.call(fileList || []);
    if (!files.length) {
      return;
    }
    visualSetParseError("visualReceiptParseError", "");
    Promise.all(files.map(function (file) {
      return readFileText(file).then(function (text) {
        return {name: file.name || "receipt.json", text: text};
      }).catch(function (err) {
        return {name: file.name || "receipt.json", error: err};
      });
    })).then(function (results) {
      var receipts = [];
      var sources = [];
      var errors = [];
      results.forEach(function (item) {
        if (item.error) {
          errors.push(item.name + "：读取失败：" +
            (item.error && item.error.message ? item.error.message : String(item.error)));
          return;
        }
        var parsed;
        try {
          parsed = JSON.parse(item.text);
        } catch (err) {
          errors.push(item.name + "：JSON 解析失败：" +
            (err && err.message ? err.message : String(err)));
          return;
        }
        var list = Array.isArray(parsed) ? parsed : [parsed];
        var accepted = 0;
        list.forEach(function (entry) {
          if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
            errors.push(item.name + "：回执必须是 JSON 对象");
            return;
          }
          receipts.push(entry);
          accepted += 1;
        });
        if (accepted) {
          sources.push(item.name);
        }
      });
      if (errors.length) {
        visualSetParseError("visualReceiptParseError",
          "回执解析失败（未替换当前已载回执）：" + errors.join("；"));
        return;
      }
      state.visual.receipt.receipts = receipts;
      state.visual.receipt.sources = sources;
      renderReceiptControlsSummary();
      markVisualDirty("已载入回执 " + receipts.length +
        " 份：点击刷新生成 receipt 视图。");
    }).catch(function (err) {
      visualSetParseError("visualReceiptParseError",
        "回执读取失败：" + (err && err.message ? err.message : String(err)));
    });
  }

  function visualSelectPreviewField() {
    var text = state.visual.text;
    if (state.visual.lastView && state.visual.lastKind === "text" &&
        !state.visual.dirty) {
      var entries = visualTextEntries(state.visual.lastView.data || {});
      var preferred = entries.filter(function (entry) {
        return entry.field === text.previewField &&
          (!text.npc || entry.npc === text.npc);
      })[0] || entries.filter(function (entry) {
        return entry.field === text.previewField;
      })[0] || entries[0];
      if (preferred) {
        state.visual.text.activePreview = {
          npc: preferred.npc,
          field: preferred.field,
          preview: preferred.preview
        };
        applyTextActivePreview();
        return;
      }
    }
    visualUpdateTextExportHint();
  }

  function visualExportShot() {
    var active = state.visual.text.activePreview;
    if (!active || !active.preview) {
      visualSetExportStatus("尚未生成 text 视图预览：请先刷新 text 视图并选择导出字段。");
      setVisualStatus("截图导出需要先刷新 text 视图。", "warn");
      return;
    }
    if (!M.visualDialogSvg) {
      visualSetExportStatus("模型层缺少 visualDialogSvg，无法导出预览 SVG。");
      setVisualStatus("截图导出不可用：模型层缺少 visualDialogSvg。", "error");
      return;
    }
    var svg = M.visualDialogSvg(active.preview, {
      npc: active.npc,
      field: active.field,
      patch_id: (state.model && state.model.patch_id) || "",
      defn_sha256: viewInputSha(),
      language: state.visual.text.language,
      font: state.visual.text.font,
      line_width: state.visual.text.lineWidth
    });
    if (!svg) {
      visualSetExportStatus("预览数据为空，未生成 SVG。");
      setVisualStatus("截图导出：预览数据为空。", "warn");
      return;
    }
    var identity = active.preview.preview_identity &&
      typeof active.preview.preview_identity === "object"
      ? M.clone(active.preview.preview_identity) : {};
    identity.schema = "deterline.visual-shot/v1";
    identity.tool_version = state.meta && state.meta.tool_version
      ? String(state.meta.tool_version) : "";
    identity.npc = active.npc;
    identity.text_field = active.field;
    if (!identity.defn_sha256) {
      identity.defn_sha256 = viewInputSha();
    }
    identity.source = "Deterline 工作台原创合成 SVG 预览（不含游戏资产/真实路径）";
    var base = visualSafeFilename((state.model && state.model.patch_id) || "visual",
      "_" + active.npc + "_" + active.field);
    downloadText(base + ".svg", svg, "image/svg+xml;charset=utf-8");
    downloadText(base + "_identity.json",
      JSON.stringify(identity, null, 2) + "\n",
      "application/json;charset=utf-8");
    visualSetExportStatus("已导出预览 SVG 与身份 JSON：" + base +
      ".svg / " + base + "_identity.json（原创合成样式与文本，记录定义身份）。");
    setVisualStatus("已导出原创对话预览 SVG 与身份 JSON（不写盘）。", "ok");
  }

  function visualBuildBundleRequest() {
    if (!state.model) {
      return {ok: false, error: "尚未载入模型：无法导出审核资料包。"};
    }
    if (!M.visualRequestShouldIncludeModel("bundle", true, !!state.model)) {
      return {ok: false, error: "当前模型不适用于 bundle 顶层请求，无法导出审核资料包。"};
    }
    var requests = [];
    var baseKinds = ["route", "room", "text"];
    for (var i = 0; i < baseKinds.length; i += 1) {
      var built = visualBuildRequest(baseKinds[i], false);
      if (!built.ok) {
        return {ok: false, error: baseKinds[i] + " 请求构建失败：" + built.error};
      }
      requests.push(built.request);
    }
    if (state.visual.session.trace.length ||
        String(state.visual.session.traceBText || "").trim()) {
      var sessionBuilt = visualBuildRequest("session", false);
      if (!sessionBuilt.ok) {
        return {ok: false, error: "session 请求构建失败：" + sessionBuilt.error};
      }
      requests.push(sessionBuilt.request);
    }
    if (String(state.visual.diff.structuredText || "").trim()) {
      var diffBuilt = visualBuildRequest("diff", false);
      if (!diffBuilt.ok) {
        return {ok: false, error: "diff 请求构建失败：" + diffBuilt.error};
      }
      requests.push(diffBuilt.request);
    }
    if (state.visual.receipt.receipts.length) {
      var receiptBuilt = visualBuildRequest("receipt", false);
      if (!receiptBuilt.ok) {
        return {ok: false, error: "receipt 请求构建失败：" + receiptBuilt.error};
      }
      requests.push(receiptBuilt.request);
    }
    return {
      ok: true,
      request: {
        schema: visualRequestSchema(),
        kind: "bundle",
        title: "Deterline 可视推演审核资料包（只读纯 JSON）",
        model: state.model,
        requests: requests
      }
    };
  }

  function renderBundleView(container, view, data) {
    var parts = visualBundleViewParts(view, data);
    var card = el("div", {className: "visual-subcard visual-bundle-view"});
    card.appendChild(el("h3", {text: "审核资料包（bundle）"}));
    var summary = "schema=" + parts.schema +
      " · definition_sha256=" + (parts.definitionSha || "—") +
      " · 子视图 " + parts.views.length +
      " · 命令 " + parts.commands.length +
      " · 限制 " + parts.limitations.length;
    if (parts.title) {
      summary = parts.title + " · " + summary;
    }
    card.appendChild(el("p", {
      className: "visual-summary-line",
      text: summary
    }));

    card.appendChild(el("h4", {text: "子视图（" + parts.views.length + "）"}));
    if (!parts.views.length) {
      card.appendChild(el("p", {className: "hint", text: "bundle 未包含子视图。"}));
    } else {
      var viewList = el("ul", {className: "visual-bundle-view-list"});
      parts.views.forEach(function (child, index) {
        var item = child && typeof child === "object" ? child : {};
        var childKind = item.kind !== undefined && item.kind !== null
          ? String(item.kind) : "?";
        var childSchema = item.schema !== undefined && item.schema !== null
          ? String(item.schema) : "—";
        var warningsCount = Array.isArray(item.warnings)
          ? item.warnings.length : 0;
        var input = item.input && typeof item.input === "object"
          ? item.input : {};
        var inputSha = input.sha256 !== undefined && input.sha256 !== null
          ? String(input.sha256) : "";
        var defnSha = input.defn_sha256 !== undefined &&
          input.defn_sha256 !== null ? String(input.defn_sha256) : "";
        var line = "#" + (index + 1) + " " + childKind +
          " · schema " + childSchema +
          " · warnings " + warningsCount +
          " · input sha256 " + (inputSha || "—") +
          (defnSha ? " · input defn_sha256 " + defnSha : "");
        var li = el("li");
        li.appendChild(el("span", {text: line}));
        if (Array.isArray(item.warnings) && item.warnings.length) {
          var warnList = el("ul", {className: "visual-bundle-child-warnings"});
          item.warnings.slice(0, 5).forEach(function (warning) {
            warnList.appendChild(el("li", {
              className: "hint",
              text: "⚠ " + String(warning)
            }));
          });
          li.appendChild(warnList);
        }
        viewList.appendChild(li);
      });
      card.appendChild(viewList);
    }

    card.appendChild(el("h4", {text: "占位命令（" + parts.commands.length + "）"}));
    if (!parts.commands.length) {
      card.appendChild(el("p", {className: "hint", text: "bundle 未包含占位命令。"}));
    } else {
      var cmdList = el("ul", {className: "visual-command-list"});
      parts.commands.forEach(function (cmd) {
        if (cmd === null || cmd === undefined) {
          return;
        }
        var line;
        if (typeof cmd === "object") {
          var label = cmd.label !== undefined && cmd.label !== null
            ? String(cmd.label)
            : (cmd.kind !== undefined && cmd.kind !== null
              ? String(cmd.kind) : "");
          var command = cmd.command !== undefined && cmd.command !== null
            ? String(cmd.command) : "—";
          line = (label ? label + "：" : "") + command;
          if (cmd.report_hint) {
            line += " · " + String(cmd.report_hint);
          }
        } else {
          line = String(cmd);
        }
        cmdList.appendChild(el("li", {text: line}));
      });
      card.appendChild(cmdList);
    }

    card.appendChild(el("h4", {text: "限制与边界（" + parts.limitations.length + "）"}));
    if (!parts.limitations.length) {
      card.appendChild(el("p", {className: "hint", text: "bundle 未声明限制说明。"}));
    } else {
      var limitList = el("ul", {className: "visual-next-steps"});
      parts.limitations.forEach(function (line) {
        if (line === null || line === undefined) {
          return;
        }
        limitList.appendChild(el("li", {text: String(line)}));
      });
      card.appendChild(limitList);
    }
    container.appendChild(card);
  }

  function renderVisualBundleSummary(view) {
    var host = byId("visualBundleSummary");
    if (!host) {
      return;
    }
    clear(host);
    var views = Array.isArray(view.views) ? view.views
      : (view.data && Array.isArray(view.data.views) ? view.data.views : []);
    var commands = Array.isArray(view.commands) ? view.commands
      : (view.data && Array.isArray(view.data.commands) ? view.data.commands : []);
    var limitations = Array.isArray(view.limitations) ? view.limitations
      : (view.data && Array.isArray(view.data.limitations)
        ? view.data.limitations : []);
    host.appendChild(el("p", {
      className: "visual-summary-line",
      text: "审核资料包：" + String(view.schema || "deterline.visual-bundle/v1") +
        " · 子视图 " + views.length + "（" + views.map(function (v) {
          return String(v && v.kind || "?");
        }).join(" / ") + "）· 占位命令 " + commands.length +
        " · definition_sha256 " +
        M.visualFormatSha(view.definition_sha256 || "", 12)
    }));
    if (limitations.length) {
      var ul = el("ul", {className: "visual-next-steps"});
      limitations.forEach(function (line) {
        ul.appendChild(el("li", {text: String(line)}));
      });
      host.appendChild(ul);
    }
    if (commands.length) {
      var cmdList = el("ul", {className: "visual-command-list"});
      commands.slice(0, 8).forEach(function (cmd) {
        if (!cmd || typeof cmd !== "object") {
          return;
        }
        cmdList.appendChild(el("li", {
          text: (cmd.label ? String(cmd.label) + "：" : "") +
            String(cmd.command || "—")
        }));
      });
      host.appendChild(cmdList);
    }
  }

  function visualExportBundle() {
    var built = visualBuildBundleRequest();
    if (!built.ok) {
      visualSetExportStatus(built.error);
      setVisualStatus(built.error, "warn");
      return;
    }
    visualSetExportStatus("正在生成审核资料包（bundle，只读）…");
    apiJson("POST", "/api/visual", built.request).then(function (view) {
      if (!view || typeof view !== "object" || view.ok === false) {
        throw new Error((view && view.error) || "服务端返回无效 bundle");
      }
      renderVisualBundleSummary(view);
      var base = visualSafeFilename((state.model && state.model.patch_id) || "visual",
        "_visual_bundle");
      downloadText(base + ".json", JSON.stringify(view, null, 2) + "\n",
        "application/json;charset=utf-8");
      visualSetExportStatus("已导出审核资料包：" + base + ".json（" +
        (Array.isArray(view.views) ? view.views.length : 0) +
        " 个子视图；路径已脱敏，含占位 CLI 命令）。");
      setVisualStatus("审核资料包已导出（纯 JSON，不含游戏文件/本机绝对路径）。", "ok");
    }).catch(function (err) {
      var msg = visualErrorMessage(err);
      visualSetExportStatus("审核资料包生成失败：" + msg);
      setVisualStatus("审核资料包生成失败：" + msg, "error");
    });
  }

  function visualExportReceipt() {
    var view = state.visual.lastView;
    if (!view || view.kind !== "receipt") {
      visualSetExportStatus("尚未生成 receipt 视图：请先刷新 receipt 视图。");
      setVisualStatus("导出最小记录需要先刷新 receipt 视图。", "warn");
      return;
    }
    var data = M.clone(view.data || {});
    var stage = state.visual.receipt.stage || "all";
    var stages = Array.isArray(data.stages) ? data.stages : [];
    if (stage !== "all") {
      stages = stages.filter(function (entry) {
        return entry && String(entry.stage || "") === stage;
      });
    }
    var chain = data.hash_chain && typeof data.hash_chain === "object"
      ? data.hash_chain : {};
    var minimal = {
      schema: view.schema,
      kind: "receipt",
      tool_version: view.tool_version,
      input: view.input,
      warnings: view.warnings,
      legend: view.legend,
      a11y: view.a11y,
      data: {
        filter: stage,
        stages: stages,
        hash_chain: chain,
        backup_points: Array.isArray(data.backup_points) ? data.backup_points
          : (Array.isArray(chain.backup_points) ? chain.backup_points : []),
        continuity: Array.isArray(data.continuity) ? data.continuity
          : (Array.isArray(chain.continuity) ? chain.continuity : []),
        conversion: Array.isArray(data.conversion) ? data.conversion : [],
        notes: Array.isArray(data.notes) ? data.notes : [],
        limitations: data.limitations
      }
    };
    var base = visualSafeFilename((state.model && state.model.patch_id) ||
      (view.input && view.input.defn_sha256) || "visual", "_receipt_" + stage);
    downloadText(base + ".json", JSON.stringify(minimal, null, 2) + "\n",
      "application/json;charset=utf-8");
    visualSetExportStatus("已导出阶段最小记录：" + base + ".json（筛选 " + stage +
      " · " + stages.length + " 个阶段；仅脱敏数据）。");
    setVisualStatus("已导出 receipt 阶段最小记录 JSON。", "ok");
  }

  function visualCopyHandoff() {
    var node = byId("visualHandoff");
    var text = node && node.textContent ? node.textContent.trim() : "";
    if (!text) {
      text = "python run.py --action visual --value <request.json> --json";
    }
    copyText(text).then(function () {
      visualSetExportStatus("已复制 CLI 交接命令（占位 <request.json>；工作台不执行，实际回前台 CLI）。");
      setVisualStatus("已复制 CLI 交接命令。", "ok");
    }).catch(function (err) {
      visualSetExportStatus("复制交接命令失败：" +
        (err && err.message ? err.message : String(err)));
    });
  }

  function bindVisualEvents() {
    visualOn("visualKind", "change", function () {
      var select = byId("visualKind");
      state.visual.kind = select ? String(select.value || "route") : "route";
      saveVisualPrefs();
      renderVisualControls();
      renderVisualPanel();
    });
    visualOn("visualRefresh", "click", function () {
      saveVisualPrefs();
      requestVisual();
    });

    /* route */
    visualOn("visualRouteStart", "change", function () {
      var select = byId("visualRouteStart");
      state.visual.route.start = select ? String(select.value || "") : "";
      saveVisualPrefs();
      markVisualDirty("起点房间已变化：点击刷新生成 route 视图。");
    });
    visualOn("visualRouteGoals", "change", function () {
      var input = byId("visualRouteGoals");
      var rooms = visualModelRooms();
      var raw = input ? String(input.value || "") : "";
      var seen = {};
      var list = [];
      raw.split(/[,，\s]+/).forEach(function (piece) {
        var alias = String(piece || "").trim();
        if (!alias || seen[alias]) {
          return;
        }
        if (rooms.indexOf(alias) >= 0) {
          seen[alias] = true;
          list.push(alias);
        }
      });
      state.visual.route.goals = list;
      saveVisualPrefs();
      renderVisualControls();
      markVisualDirty("目标房间已变化：点击刷新生成 route 视图。");
    });
    visualOn("visualCompareText", "input", function () {
      var node = byId("visualCompareText");
      state.visual.route.compareText = node ? String(node.value || "") : "";
      markVisualDirty("候选 B 文本已变化：点击刷新生成 route 图差异。");
    });

    /* room */
    visualOn("visualRoomSelect", "change", function () {
      var select = byId("visualRoomSelect");
      state.visual.room.room = select ? String(select.value || "") : "";
      saveVisualPrefs();
      var last = state.visual.lastView;
      if (!state.visual.dirty && last && last.kind === "room") {
        renderVisualView(last, {fromCache: true});
      } else {
        markVisualDirty("房间选择已变化：点击刷新生成 room 视图。");
      }
    });
    ["x", "y", "w", "h"].forEach(function (key) {
      var id = "visualRoomViewport" + key.toUpperCase();
      visualOn(id, "input", function () {
        var node = byId(id);
        state.visual.room.viewport[key] = node ? String(node.value || "") : "";
        saveVisualPrefs();
        markVisualDirty("视口参数已变化：点击刷新生成 room 视图。");
      });
    });
    visualOn("visualRoomBaseInput", "change", function () {
      var input = byId("visualRoomBaseInput");
      var files = input && input.files ? input.files : [];
      var file = files.length ? files[0] : null;
      if (input) {
        input.value = "";
      }
      if (!file) {
        return;
      }
      visualReadPngFile(file).then(function (payload) {
        state.visual.room.baseMap = {
          kind: "inline",
          mime: "image/png",
          name: payload.name,
          data_base64: payload.base64
        };
        renderRoomBaseInfo();
        markVisualDirty("已读取 PNG 底图（仅内存）：点击刷新由服务端校验并显示。");
      }).catch(function (err) {
        var info = byId("visualRoomBaseInfo");
        if (info) {
          info.textContent = "底图导入失败：" +
            (err && err.message ? err.message : String(err));
        }
        setVisualStatus("底图导入失败：" +
          (err && err.message ? err.message : String(err)), "warn");
      });
    });
    visualOn("visualRoomBaseClear", "click", function () {
      state.visual.room.baseMap = null;
      renderRoomBaseInfo();
      markVisualDirty("底图已清除：点击刷新回到原创示意框（schematic）。");
    });

    /* session */
    visualOn("visualSessionNpc", "change", function () {
      var select = byId("visualSessionNpc");
      state.visual.session.npc = select ? String(select.value || "") : "";
      state.visual.session.answer = "";
      renderSessionAnswerState();
      saveVisualPrefs();
    });
    visualOn("visualSessionAnswer", "change", function () {
      var select = byId("visualSessionAnswer");
      state.visual.session.answer = select ? String(select.value || "") : "";
    });
    visualOn("visualSessionRoom", "change", function () {
      var select = byId("visualSessionRoom");
      state.visual.session.room = select ? String(select.value || "") : "";
      saveVisualPrefs();
    });
    visualOn("visualSessionLoadCode", "input", function () {
      var node = byId("visualSessionLoadCode");
      state.visual.session.loadCode = node ? String(node.value || "") : "";
    });
    visualOn("visualAddTrigger", "click", function () {
      var nid = state.visual.session.npc;
      if (!nid) {
        setVisualStatus("请选择要触发的 NPC。", "warn");
        return;
      }
      var spec = visualNpcSpec(nid) || {};
      var isChoice = typeof spec.prompt === "string" &&
        spec.prompt.indexOf("\\C") >= 0;
      var event = {event: "trigger", npc: nid};
      if (isChoice) {
        var answer = state.visual.session.answer;
        if (answer !== "yes" && answer !== "no") {
          var answerSelect = byId("visualSessionAnswer");
          if (answerSelect && (answerSelect.value === "yes" ||
              answerSelect.value === "no")) {
            answer = answerSelect.value;
          }
        }
        if (answer !== "yes" && answer !== "no") {
          setVisualStatus("选择型 NPC 的 trigger 需要 answer=yes 或 no。", "warn");
          return;
        }
        event.answer = answer;
      }
      visualAddSessionEvent(event,
        "trigger " + nid + (event.answer ? "（" + event.answer + "）" : ""));
    });
    visualOn("visualAddReenter", "click", function () {
      var event = {event: "reenter"};
      if (state.visual.session.room) {
        event.room = state.visual.session.room;
      }
      visualAddSessionEvent(event, "reenter" +
        (event.room ? " " + event.room : ""));
    });
    visualOn("visualAddSave", "click", function () {
      visualAddSessionEvent({event: "save"}, "save");
    });
    visualOn("visualAddLoad", "click", function () {
      var codeNode = byId("visualSessionLoadCode");
      var raw = codeNode ? String(codeNode.value || "").trim() : "";
      var event = {event: "load"};
      if (raw !== "") {
        if (!/^-?\d+$/.test(raw)) {
          setVisualStatus("load code 必须是整数或留空。", "warn");
          return;
        }
        event.code = parseInt(raw, 10);
      }
      visualAddSessionEvent(event,
        "load" + (event.code !== undefined ? " code=" + event.code : ""));
    });
    visualOn("visualSessionStep", "click", function () {
      saveVisualPrefs();
      requestVisual();
    });
    visualOn("visualSessionClear", "click", function () {
      state.visual.session.trace = [];
      renderSessionTraceList();
      markVisualDirty("trace 已清空：点击刷新生成 session 初始快照。");
    });
    visualOn("visualTraceB", "input", function () {
      var node = byId("visualTraceB");
      state.visual.session.traceBText = node ? String(node.value || "") : "";
      markVisualDirty("候选 B 轨迹已变化：点击步进/刷新生成对比。");
    });

    /* text */
    visualOn("visualTextNpc", "change", function () {
      var select = byId("visualTextNpc");
      state.visual.text.npc = select ? String(select.value || "") : "";
      saveVisualPrefs();
      markVisualDirty("text NPC 过滤已变化：点击刷新生成 text 视图。");
    });
    visualOn("visualTextLanguage", "change", function () {
      var select = byId("visualTextLanguage");
      state.visual.text.language = select ? String(select.value || "zh") : "zh";
      saveVisualPrefs();
      markVisualDirty("语言已变化：点击刷新比较溢出与字形缺口。");
    });
    visualOn("visualTextFont", "change", function () {
      var select = byId("visualTextFont");
      state.visual.text.font = select ? String(select.value || "typer31_cjk")
        : "typer31_cjk";
      saveVisualPrefs();
      markVisualDirty("字体已变化：点击刷新比较溢出与缺字。");
    });
    visualOn("visualTextLineWidth", "input", function () {
      var node = byId("visualTextLineWidth");
      state.visual.text.lineWidth = node ? String(node.value || "") : "";
      saveVisualPrefs();
      markVisualDirty("行宽已变化：点击刷新重新计算溢出。");
    });
    visualOn("visualTextGlyphChars", "input", function () {
      var node = byId("visualTextGlyphChars");
      state.visual.text.glyphChars = node ? String(node.value || "") : "";
      markVisualDirty("字形清单已变化：点击刷新检查缺字。");
    });
    visualOn("visualTextPreviewField", "change", function () {
      var select = byId("visualTextPreviewField");
      state.visual.text.previewField = select ? String(select.value || "prompt")
        : "prompt";
      visualSelectPreviewField();
    });

    /* diff */
    visualOn("visualDiffFile", "change", function () {
      var input = byId("visualDiffFile");
      var files = input && input.files ? input.files : [];
      var file = files.length ? files[0] : null;
      if (input) {
        input.value = "";
      }
      if (file) {
        visualLoadDiffFile(file);
      }
    });
    visualOn("visualDiffClear", "click", function () {
      state.visual.diff.structuredText = "";
      state.visual.diff.expectedText = "";
      state.visual.diff.structuredBText = "";
      state.visual.diff.linksText = "";
      state.visual.diff.highlight = null;
      visualSetControlValue(byId("visualStructuredInput"), "");
      visualSetControlValue(byId("visualDiffExpected"), "");
      visualSetControlValue(byId("visualDiffStructuredB"), "");
      visualSetControlValue(byId("visualDiffLinks"), "");
      visualSetParseError("visualDiffParseError", "");
      markVisualDirty("diff 输入已清空。");
    });
    [["visualStructuredInput", "structuredText", "structured"],
      ["visualDiffExpected", "expectedText", "expected"],
      ["visualDiffStructuredB", "structuredBText", "structured_b"],
      ["visualDiffLinks", "linksText", "links"]].forEach(function (pair) {
      visualOn(pair[0], "input", function () {
        var node = byId(pair[0]);
        state.visual.diff[pair[1]] = node ? String(node.value || "") : "";
        visualSetParseError("visualDiffParseError", "");
        markVisualDirty("diff 输入（" + pair[2] + "）已变化：点击刷新生成 diff 视图。");
      });
    });

    /* receipt */
    visualOn("visualReceiptInput", "change", function () {
      var input = byId("visualReceiptInput");
      var files = input && input.files
        ? Array.prototype.slice.call(input.files) : [];
      if (input) {
        input.value = "";
      }
      if (files.length) {
        visualLoadReceiptFiles(files);
      }
    });
    visualOn("visualReceiptClear", "click", function () {
      state.visual.receipt.receipts = [];
      state.visual.receipt.sources = [];
      visualSetParseError("visualReceiptParseError", "");
      renderReceiptControlsSummary();
      markVisualDirty("回执已清空：点击刷新生成全缺失阶段链与补齐建议。");
    });
    visualOn("visualStageFilter", "change", function () {
      var select = byId("visualStageFilter");
      var value = select ? String(select.value || "all") : "all";
      state.visual.receipt.stage = value;
      saveVisualPrefs();
      if (state.visual.kind === "receipt" && state.visual.lastView &&
          state.visual.lastView.kind === "receipt") {
        requestVisual();
      } else {
        markVisualDirty("阶段筛选已变化：点击刷新生成 receipt 视图。");
      }
    });

    /* 高级：原样 visual 请求 JSON（直接 POST /api/visual；不附加 model） */
    visualOn("visualRequestJson", "input", function () {
      var node = byId("visualRequestJson");
      state.visual.rawRequestText = node ? String(node.value || "") : "";
      visualSetParseError("visualRequestParseError", "");
    });
    visualOn("visualRequestFile", "change", function () {
      var input = byId("visualRequestFile");
      var files = input && input.files ? input.files : [];
      var file = files.length ? files[0] : null;
      if (input) {
        input.value = "";
      }
      if (!file) {
        return;
      }
      readFileText(file).then(function (text) {
        var body = String(text || "");
        state.visual.rawRequestText = body;
        visualSetControlValue(byId("visualRequestJson"), body);
        visualSetParseError("visualRequestParseError", "");
        setVisualStatus("已读取请求文件 " + String(file.name || "request.json") +
          "：点击「校验并应用请求 JSON」或「刷新当前视图」发送原样只读请求。", "");
      }).catch(function (err) {
        var message = "读取请求 JSON 文件失败：" +
          (err && err.message ? err.message : String(err));
        visualSetParseError("visualRequestParseError", message);
        showVisualError(message);
      });
    });
    visualOn("visualRequestApply", "click", function () {
      var node = byId("visualRequestJson");
      var text = node ? String(node.value || "") : "";
      var raw = text.trim();
      if (!raw) {
        var emptyMsg = "请粘贴或载入 visual 请求 JSON 对象。";
        visualSetParseError("visualRequestParseError", emptyMsg);
        showVisualError(emptyMsg);
        return;
      }
      var parsed = visualParseJsonText(text, "visual 请求");
      if (!parsed.ok) {
        visualSetParseError("visualRequestParseError", parsed.error);
        showVisualError(parsed.error);
        return;
      }
      if (!parsed.value || typeof parsed.value !== "object" ||
          Array.isArray(parsed.value)) {
        var shapeMsg = "visual 请求 JSON 顶层必须是对象（例如 {\"kind\":\"route\",...}）。";
        visualSetParseError("visualRequestParseError", shapeMsg);
        showVisualError(shapeMsg);
        return;
      }
      state.visual.rawRequestText = text;
      visualSetParseError("visualRequestParseError", "");
      requestVisual();
    });
    visualOn("visualRequestClear", "click", function () {
      state.visual.rawRequestText = "";
      visualSetControlValue(byId("visualRequestJson"), "");
      var node = byId("visualRequestJson");
      if (node) {
        node.value = "";
      }
      visualSetParseError("visualRequestParseError", "");
      markVisualDirty("已清除原样请求：回到参数构造，点击刷新生成当前视图。");
      renderVisualPanel();
    });

    /* 导出与交接 */
    visualOn("visualExportShot", "click", visualExportShot);
    visualOn("visualExportBundle", "click", visualExportBundle);
    visualOn("visualExportReceipt", "click", visualExportReceipt);
    visualOn("visualCopyHandoff", "click", visualCopyHandoff);
  }

  /* ------------------------------------------------------------------ *
   * D04 创作流转事件绑定、请求执行、结果摘要与导入导出
   * ------------------------------------------------------------------ */

  function authoringOn(id, eventName, handler) {
    var node = byId(id);
    if (node) {
      node.addEventListener(eventName, handler);
    }
  }

  function authoringSetParseError(message) {
    var node = byId("authoringRequestParseError");
    if (!node) {
      return;
    }
    node.textContent = message ? String(message) : "";
  }

  function setAuthoringStatus(message, kind) {
    var area = byId("authoringStatus");
    if (!area) {
      setStatus(message, kind);
      return;
    }
    area.textContent = String(message === null || message === undefined ? "" : message);
    area.className = "authoring-status" + (kind ? " " + kind : "");
  }

  function authoringErrorDetails(err) {
    var data = err && err.data && typeof err.data === "object" ? err.data : null;
    var code = "";
    var message = "";
    if (err && err.data && err.data.code !== undefined &&
        err.data.code !== null && err.data.code !== "") {
      code = String(err.data.code);
    }
    if (err && err.data && err.data.error !== undefined &&
        err.data.error !== null && err.data.error !== "") {
      message = String(err.data.error);
    } else if (data && data.message !== undefined && data.message !== null) {
      message = String(data.message);
    }
    if (!message) {
      message = err && err.message ? String(err.message) : String(err);
    }
    if (!code && err && err.status) {
      code = "HTTP " + String(err.status);
    }
    return {code: code, message: message};
  }

  function authoringErrorMessage(err) {
    var details = authoringErrorDetails(err);
    return details.code
      ? details.message + "（code " + details.code + "）"
      : details.message;
  }

  function authoringEnsureOps() {
    var a = state.authoring;
    if (M && M.authoringNormalizeMeta && !state.authoringMeta) {
      state.authoringMeta = M.authoringNormalizeMeta(null);
    }
    if (!a.ops || typeof a.ops !== "object") {
      a.ops = M && M.authoringNormalizeOps
        ? M.authoringNormalizeOps(null)
        : {project: [], localization: [], assets: []};
    }
    if (!a.metaSource) {
      a.metaSource = "内置兜底（尚未读取 /api/meta）";
    }
  }

  function authoringNormalizeSelection() {
    authoringEnsureOps();
    var a = state.authoring;
    if (AUTHORING_MODULES.indexOf(a.module) < 0) {
      a.module = "project";
    }
    var map = a.ops && typeof a.ops === "object" ? a.ops : {};
    var list = Array.isArray(map[a.module]) ? map[a.module] : [];
    if (!list.length && M && M.authoringFallbackOps) {
      var fallback = M.authoringFallbackOps();
      if (fallback && Array.isArray(fallback[a.module]) &&
          fallback[a.module].length) {
        list = fallback[a.module];
      }
    }
    var op = typeof a.op === "string" ? a.op.trim() : "";
    if (!op || list.indexOf(op) < 0) {
      op = list.length ? list[0] : "";
    }
    a.op = op;
  }

  function authoringApplyPrefs(prefs) {
    if (!prefs || typeof prefs !== "object") {
      return;
    }
    if (typeof prefs.module === "string" &&
        AUTHORING_MODULES.indexOf(prefs.module.trim()) >= 0) {
      state.authoring.module = prefs.module.trim();
    }
    if (typeof prefs.op === "string" && prefs.op.trim()) {
      state.authoring.op = prefs.op.trim();
    }
  }

  function authoringCollectPrefs() {
    var a = state.authoring;
    return {
      module: a.module,
      op: a.op
    };
  }

  function saveAuthoringPrefs() {
    try {
      if (!root.localStorage || !M.authoringPrefsSerialize) {
        return;
      }
      root.localStorage.setItem(
        AUTHORING_PREFS_KEY, M.authoringPrefsSerialize(authoringCollectPrefs()));
    } catch (err) {
      /* quota / 禁用 localStorage：忽略，不影响请求 */
    }
  }

  function loadAuthoringPrefs() {
    authoringEnsureOps();
    try {
      if (root.localStorage && M.authoringPrefsParse) {
        var raw = root.localStorage.getItem(AUTHORING_PREFS_KEY);
        if (raw) {
          authoringApplyPrefs(M.authoringPrefsParse(raw));
        }
      }
    } catch (err) {
      /* localStorage 禁用或内容损坏：回落默认偏好 */
    }
    authoringNormalizeSelection();
    renderAuthoringControls();
    renderAuthoringPresets();
    authoringMaybeUpdateTemplate();
    renderAuthoringPanel();
  }

  function authoringApplyMeta(meta) {
    if (!M) {
      return;
    }
    var hasMeta = !!(meta && typeof meta === "object" && meta.authoring &&
      typeof meta.authoring === "object" && !Array.isArray(meta.authoring));
    if (M.authoringNormalizeMeta) {
      state.authoringMeta = M.authoringNormalizeMeta(hasMeta ? meta : null);
    }
    if (M.authoringNormalizeOps) {
      state.authoring.ops = M.authoringNormalizeOps(hasMeta ? meta : null);
    }
    var hasOps = hasMeta && meta.authoring.ops &&
      typeof meta.authoring.ops === "object" &&
      !Array.isArray(meta.authoring.ops);
    state.authoring.metaSource = hasOps
      ? "/api/meta authoring" : "内置兜底（meta 未提供 authoring.ops）";
    authoringNormalizeSelection();
    renderAuthoringControls();
    renderAuthoringPresets();
    renderAuthoringModelHint();
    if (state.activeTab === "authoring") {
      renderAuthoringPanel();
    }
  }

  function renderAuthoringModelHint() {
    var host = byId("authoringModelHint");
    if (!host) {
      return;
    }
    var model = state.model;
    if (model && typeof model === "object") {
      var patch = typeof model.patch_id === "string" && model.patch_id
        ? model.patch_id : "未命名";
      host.textContent = "当前已载入模型（patch_id：" + patch +
        "，schema " + String(model.schema || "—") +
        "）可供参考或粘贴到 defn_text；工作台不会自动把 model 注入 authoring 请求。";
    } else {
      host.textContent = "当前尚未载入模型：如请求需要 defn_text，可打开 YAML 或载入演示后参考，" +
        "也可直接粘贴定义文本；工作台不会自动把 model 注入 authoring 请求。";
    }
  }

  function onAuthoringModelChanged() {
    renderAuthoringModelHint();
  }

  function renderAuthoringControls() {
    authoringEnsureOps();
    var a = state.authoring;
    var moduleSelect = byId("authoringModule");
    if (moduleSelect) {
      var moduleValue = AUTHORING_MODULES.indexOf(a.module) >= 0
        ? a.module : "project";
      if (moduleSelect.value !== moduleValue) {
        moduleSelect.value = moduleValue;
      }
    }
    var map = a.ops && typeof a.ops === "object" ? a.ops : {};
    var list = Array.isArray(map[a.module]) ? map[a.module].slice() : [];
    if (!list.length && M && M.authoringFallbackOps) {
      var fallback = M.authoringFallbackOps();
      list = fallback && Array.isArray(fallback[a.module])
        ? fallback[a.module] : [];
    }
    var items = list.map(function (op) {
      return {value: op, text: op};
    });
    fillVisualSelect(byId("authoringOp"), items, a.op);
    var info = byId("authoringMetaInfo");
    if (info) {
      var meta = state.authoringMeta || {};
      var counts = meta.counts && typeof meta.counts === "object"
        ? meta.counts : {};
      var total = typeof meta.total_ops === "number" ? meta.total_ops : 0;
      info.textContent = "操作列表来源：" + (a.metaSource || "内置兜底") +
        " · 共 " + String(total) + " 个 op（project " +
        String(counts.project || 0) + " / localization " +
        String(counts.localization || 0) + " / assets " +
        String(counts.assets || 0) + "）· 接口 POST " +
        AUTHORING_ENDPOINT + "（纯 JSON 只读）";
    }
    renderAuthoringModelHint();
  }

  function renderAuthoringPresets() {
    var host = byId("authoringPresets");
    if (!host || !M || !M.authoringPresetList) {
      return;
    }
    clear(host);
    var presets = M.authoringPresetList();
    (Array.isArray(presets) ? presets : []).forEach(function (preset) {
      if (!preset || typeof preset !== "object" || !preset.request) {
        return;
      }
      var label = preset.label !== undefined && preset.label !== null
        ? String(preset.label)
        : String(preset.module || "") + " · " + String(preset.op || "");
      var btn = el("button", {
        type: "button",
        className: "authoring-preset-button",
        text: label,
        data: {
          module: String(preset.module || ""),
          op: String(preset.op || "")
        }
      });
      btn.addEventListener("click", function () {
        authoringApplyPreset(preset);
      });
      host.appendChild(btn);
    });
  }

  function authoringApplyPreset(preset) {
    if (!preset || typeof preset !== "object" || !preset.request ||
        typeof preset.request !== "object" || Array.isArray(preset.request)) {
      return;
    }
    authoringEnsureOps();
    var a = state.authoring;
    var module = String(preset.request.module || preset.module || "");
    var op = String(preset.request.op || preset.op || "");
    if (AUTHORING_MODULES.indexOf(module) >= 0) {
      a.module = module;
    }
    if (op) {
      a.op = op;
    }
    renderAuthoringControls();
    saveAuthoringPrefs();
    var node = byId("authoringRequestJson");
    var text = JSON.stringify(preset.request, null, 2) + "\n";
    if (node) {
      node.value = text;
    }
    a.templateText = text;
    authoringSetParseError("");
    var label = M && M.authoringModuleLabel
      ? M.authoringModuleLabel(a.module) : a.module;
    setAuthoringStatus("已填充 " + label + " · " + a.op +
      " 模板：可编辑后点击「校验并执行」。", "");
  }

  function authoringMaybeUpdateTemplate() {
    var node = byId("authoringRequestJson");
    if (!node || !M || !M.authoringBuildRequestTemplate) {
      return;
    }
    var a = state.authoring;
    var current = String(node.value || "").trim();
    var previous = typeof a.templateText === "string"
      ? a.templateText.trim() : "";
    if (current && (!previous || current !== previous)) {
      return;
    }
    var template = M.authoringBuildRequestTemplate(a.module, a.op);
    var text = JSON.stringify(template, null, 2) + "\n";
    node.value = text;
    a.templateText = text;
    authoringSetParseError("");
  }

  function authoringStatusLine(summary) {
    var isError = !!(summary && summary.ok === false);
    var parts = ["状态：" + (isError ? "error" : "ok")];
    if (summary && summary.code) {
      parts.push("code " + String(summary.code));
    }
    parts.push("module " + String((summary && summary.module) ||
      state.authoring.module));
    parts.push("op " + String((summary && summary.op) || state.authoring.op));
    if (isError) {
      if (summary && summary.error) {
        parts.push("error " + String(summary.error));
      }
    } else {
      parts.push("schema " + String((summary && summary.schema) || "—"));
    }
    return parts.join(" · ");
  }

  function authoringGroupPreview(group, className) {
    var box = el("div", {className: className});
    var count = typeof group.count === "number" ? group.count : 0;
    var items = Array.isArray(group.items) ? group.items : [];
    box.appendChild(el("h6", {
      text: String(group.key) + "（共 " + String(count) + " 项，显示前 " +
        String(items.length) + " 项）"
    }));
    if (!items.length) {
      box.appendChild(el("p", {className: "hint", text: "（空）"}));
      return box;
    }
    var list = el("ul", {className: "authoring-preview-list"});
    items.forEach(function (text) {
      list.appendChild(el("li", {
        text: text === "" ? "（空文本）" : String(text)
      }));
    });
    box.appendChild(list);
    if (count > items.length) {
      box.appendChild(el("p", {
        className: "hint",
        text: "… 其余 " + String(count - items.length) +
          " 项仅在完整 JSON 中显示。"
      }));
    }
    return box;
  }

  function renderAuthoringResult(result) {
    var summary = M && M.authoringSummarizeResult
      ? M.authoringSummarizeResult(result)
      : {
        ok: result && result.ok === false ? false : true,
        schema: result && result.schema ? String(result.schema) : null,
        module: result && result.module ? String(result.module) : null,
        op: result && result.op ? String(result.op) : null,
        code: result && result.code ? String(result.code) : null,
        error: result && result.error ? String(result.error) : null,
        keys: result && typeof result === "object" ? Object.keys(result).length : 0,
        metrics: [],
        diagnostics: [],
        lists: [],
        truncated: false
      };
    setAuthoringStatus(authoringStatusLine(summary),
      summary.ok === false ? "error" : "ok");
    var host = byId("authoringResultSummary");
    if (host) {
      clear(host);
      var badges = el("div", {className: "authoring-badges"});
      var okBadge = el("span", {
        className: "visual-badge authoring-badge " +
          (summary.ok === false ? "error" : "ok")
      });
      okBadge.appendChild(el("span", {
        className: "visual-badge-glyph",
        text: summary.ok === false ? "✗" : "✓"
      }));
      okBadge.appendChild(document.createTextNode(" "));
      okBadge.appendChild(el("span", {
        text: summary.ok === false ? "失败（error）" : "成功（ok）"
      }));
      badges.appendChild(okBadge);
      var schemaBadge = el("span", {
        className: "visual-badge authoring-schema-badge info"
      });
      schemaBadge.appendChild(el("span", {
        className: "visual-badge-glyph",
        text: "§"
      }));
      schemaBadge.appendChild(document.createTextNode(" "));
      schemaBadge.appendChild(el("span", {
        text: "schema: " + (summary.schema || "—")
      }));
      badges.appendChild(schemaBadge);
      badges.appendChild(el("span", {
        className: "authoring-badge-meta",
        text: "module " + (summary.module || "—") +
          " · op " + (summary.op || "—")
      }));
      if (summary.code) {
        badges.appendChild(el("span", {
          className: "authoring-badge-meta",
          text: "code " + String(summary.code)
        }));
      }
      host.appendChild(badges);
      if (summary.error) {
        host.appendChild(el("p", {
          className: "authoring-error-text",
          text: "error: " + String(summary.error)
        }));
      }
      if (summary.metrics.length) {
        host.appendChild(el("h5", {text: "关键计数"}));
        var dl = el("dl", {className: "authoring-metrics"});
        summary.metrics.forEach(function (item) {
          dl.appendChild(el("dt", {text: String(item.key)}));
          dl.appendChild(el("dd", {text: String(item.value)}));
        });
        host.appendChild(dl);
      }
      if (summary.diagnostics.length) {
        host.appendChild(el("h5", {text: "诊断 / 错误 / 警告摘要"}));
        summary.diagnostics.forEach(function (group) {
          host.appendChild(authoringGroupPreview(
            group, "authoring-diagnostic-group"));
        });
      }
      if (summary.lists.length) {
        host.appendChild(el("h5", {text: "列表前 N 项（摘要）"}));
        summary.lists.forEach(function (group) {
          host.appendChild(authoringGroupPreview(group, "authoring-list-group"));
        });
      }
      if (!summary.metrics.length && !summary.diagnostics.length &&
          !summary.lists.length) {
        host.appendChild(el("p", {
          className: "hint",
          text: "该结果没有可摘要的计数或列表；完整 JSON 见下方。"
        }));
      }
      if (summary.truncated) {
        host.appendChild(el("p", {
          className: "hint authoring-truncated",
          text: "结果较大：概览仅显示前 N 项摘要，完整内容见下方 JSON。"
        }));
      }
    }
    var jsonNode = byId("authoringResultJson");
    if (jsonNode) {
      try {
        jsonNode.textContent = JSON.stringify(result, null, 2);
      } catch (err) {
        jsonNode.textContent = String(result);
      }
    }
    var metaNode = byId("authoringResultMeta");
    if (metaNode) {
      metaNode.textContent = "字段 " + String(summary.keys) + " 个 · 摘要" +
        (summary.truncated ? "已截断" : "完整") + " · 模块 " +
        String(summary.module || "—") + " · op " +
        String(summary.op || "—") + " · schema " +
        String(summary.schema || "—");
    }
    var exportStatus = byId("authoringExportStatus");
    if (exportStatus) {
      exportStatus.textContent = "结果已就绪：可导出或复制完整 JSON（只读结果）。";
    }
  }

  function showAuthoringRequestError(message) {
    var text = String(message === null || message === undefined ? "" : message);
    authoringSetParseError(text);
    state.authoring.lastResult = null;
    state.authoring.lastError = {code: "", message: text};
    setAuthoringStatus("状态：error · 请求未发送 · error " + text, "error");
    var host = byId("authoringResultSummary");
    if (host) {
      clear(host);
      var box = el("div", {className: "visual-error-box authoring-error-box"});
      box.appendChild(el("strong", {text: "请求 JSON 校验失败（未发送）"}));
      box.appendChild(el("p", {text: text}));
      host.appendChild(box);
    }
    var jsonNode = byId("authoringResultJson");
    if (jsonNode) {
      jsonNode.textContent = "";
    }
    var metaNode = byId("authoringResultMeta");
    if (metaNode) {
      metaNode.textContent = "请求未发送 · 请修正请求 JSON";
    }
    var exportStatus = byId("authoringExportStatus");
    if (exportStatus) {
      exportStatus.textContent = "尚未有可导出的结果。";
    }
  }

  function showAuthoringError(err) {
    var details = authoringErrorDetails(err);
    state.authoring.lastResult = null;
    state.authoring.lastError = {
      code: details.code,
      message: details.message
    };
    var statusText = "状态：error";
    if (details.code) {
      statusText += " · code " + details.code;
    }
    statusText += " · module " + state.authoring.module +
      " · op " + state.authoring.op + " · error " + details.message;
    setAuthoringStatus(statusText, "error");
    var host = byId("authoringResultSummary");
    if (host) {
      clear(host);
      var box = el("div", {className: "visual-error-box authoring-error-box"});
      box.appendChild(el("strong", {text: "authoring 请求失败"}));
      if (details.code) {
        box.appendChild(el("p", {
          className: "authoring-error-code",
          text: "code: " + details.code
        }));
      }
      box.appendChild(el("p", {text: "error: " + details.message}));
      host.appendChild(box);
    }
    var jsonNode = byId("authoringResultJson");
    if (jsonNode) {
      var payload = {ok: false, error: details.message};
      if (details.code) {
        payload.code = details.code;
      }
      jsonNode.textContent = JSON.stringify(payload, null, 2);
    }
    var metaNode = byId("authoringResultMeta");
    if (metaNode) {
      metaNode.textContent = "失败 · code " + (details.code || "—") +
        " · 未生成成功结果";
    }
    var exportStatus = byId("authoringExportStatus");
    if (exportStatus) {
      exportStatus.textContent = "失败结果不可导出；请修正请求后重试。";
    }
  }

  function authoringCheckFinite(value, depth) {
    if (depth > 64) {
      return {ok: false, error: "authoring 请求 JSON 嵌套过深（超过 64 层），已拒绝。"};
    }
    if (typeof value === "number" && !isFinite(value)) {
      return {ok: false, error: "authoring 请求 JSON 含非有限数值（NaN/Infinity），已拒绝发送。"};
    }
    if (Array.isArray(value)) {
      for (var i = 0; i < value.length; i += 1) {
        var arrayResult = authoringCheckFinite(value[i], depth + 1);
        if (!arrayResult.ok) {
          return arrayResult;
        }
      }
      return {ok: true};
    }
    if (value && typeof value === "object") {
      var keys = Object.keys(value);
      for (var j = 0; j < keys.length; j += 1) {
        var objectResult = authoringCheckFinite(value[keys[j]], depth + 1);
        if (!objectResult.ok) {
          return objectResult;
        }
      }
    }
    return {ok: true};
  }

  function authoringParseStrictJson(text) {
    var raw = String(text === null || text === undefined ? "" : text).trim();
    if (!raw) {
      return {
        empty: true,
        ok: false,
        error: "请粘贴或载入 authoring 请求 JSON 对象。"
      };
    }
    if (raw.length > 2 * 1024 * 1024) {
      return {
        empty: false,
        ok: false,
        error: "authoring 请求 JSON 过大（超过 2 MB 上限），已拒绝。"
      };
    }
    var parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (err) {
      return {
        empty: false,
        ok: false,
        error: "authoring 请求 JSON 解析失败：" +
          (err && err.message ? err.message : String(err))
      };
    }
    var finite = authoringCheckFinite(parsed, 0);
    if (!finite.ok) {
      return {empty: false, ok: false, error: finite.error};
    }
    return {empty: false, ok: true, value: parsed};
  }

  function authoringValidateRequestShape(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      return {
        ok: false,
        error: "authoring 请求 JSON 顶层必须是对象（例如 {\"schema\":\"deterline.author-request/v1\",\"module\":\"project\",\"op\":\"merge\"}）。"
      };
    }
    if (value.schema !== AUTHORING_SCHEMA) {
      return {
        ok: false,
        error: "authoring 请求 schema 必须是 " + AUTHORING_SCHEMA +
          "（收到 " + (value.schema === undefined ? "未提供" : String(value.schema)) + "）。"
      };
    }
    if (AUTHORING_MODULES.indexOf(value.module) < 0) {
      return {
        ok: false,
        error: "authoring 请求 module 必须是 project / localization / assets 之一（收到 " +
          (value.module === undefined ? "未提供" : String(value.module)) + "）。"
      };
    }
    if (typeof value.op !== "string" || !value.op || value.op.length > 80 ||
        !/^[A-Za-z0-9_.-]+$/.test(value.op)) {
      return {
        ok: false,
        error: "authoring 请求 op 必须是非空操作名（仅限字母、数字、下划线、点与连字符，最长 80 字符）。"
      };
    }
    return {ok: true};
  }

  function requestAuthoring() {
    var a = state.authoring;
    var node = byId("authoringRequestJson");
    var text = node ? String(node.value || "") : "";
    var parsed = authoringParseStrictJson(text);
    if (!parsed.ok) {
      showAuthoringRequestError(parsed.error);
      return;
    }
    var shape = authoringValidateRequestShape(parsed.value);
    if (!shape.ok) {
      showAuthoringRequestError(shape.error);
      return;
    }
    authoringSetParseError("");
    a.module = parsed.value.module;
    a.op = parsed.value.op;
    authoringEnsureOps();
    renderAuthoringControls();
    saveAuthoringPrefs();
    var seq = a.seq + 1;
    a.seq = seq;
    a.busy = true;
    a.lastError = null;
    setAuthoringStatus("正在执行 " + a.module + " · " + a.op +
      "（纯 JSON 只读请求）…", "");
    apiJson("POST", "/api/authoring", parsed.value).then(function (result) {
      if (seq !== a.seq) {
        return;
      }
      if (!result || typeof result !== "object" || Array.isArray(result)) {
        throw new Error("服务端返回了无效的 authoring 结果");
      }
      if (result.ok === false) {
        var errLike = new Error(
          typeof result.error === "string" && result.error
            ? result.error : "服务端返回失败");
        errLike.data = result;
        throw errLike;
      }
      a.busy = false;
      a.lastResult = result;
      a.lastError = null;
      renderAuthoringResult(result);
      saveAuthoringPrefs();
    }).catch(function (err) {
      if (seq !== a.seq) {
        return;
      }
      a.busy = false;
      showAuthoringError(err);
    });
  }

  function authoringResultJsonString() {
    var result = state.authoring.lastResult;
    if (!result || typeof result !== "object") {
      return "";
    }
    try {
      return JSON.stringify(result, null, 2) + "\n";
    } catch (err) {
      return "";
    }
  }

  function authoringSafeFileSegment(value, fallback) {
    var text = value === null || value === undefined ? "" : String(value).trim();
    text = text.replace(/[^A-Za-z0-9_.-]+/g, "_").replace(/^_+|_+$/g, "");
    return text || fallback || "authoring";
  }

  function authoringExportResult() {
    var statusNode = byId("authoringExportStatus");
    var text = authoringResultJsonString();
    if (!text) {
      if (statusNode) {
        statusNode.textContent = "尚未有可导出的 authoring 结果：请先成功执行请求。";
      }
      setAuthoringStatus("尚无结果可导出：请先执行请求。", "warn");
      return;
    }
    var result = state.authoring.lastResult || {};
    var mod = authoringSafeFileSegment(
      result.module || state.authoring.module, "module");
    var op = authoringSafeFileSegment(
      result.op || state.authoring.op, "op");
    var filename = "authoring_" + mod + "_" + op + ".json";
    downloadText(filename, text, "application/json;charset=utf-8");
    if (statusNode) {
      statusNode.textContent = "已导出完整结果 JSON：" + filename +
        "（只读结果，不写本地工程文件）。";
    }
    setAuthoringStatus("已导出 authoring 结果：" + filename, "ok");
  }

  function authoringCopyResult() {
    var statusNode = byId("authoringExportStatus");
    var text = authoringResultJsonString();
    if (!text) {
      if (statusNode) {
        statusNode.textContent = "尚未有可复制的 authoring 结果：请先成功执行请求。";
      }
      setAuthoringStatus("尚无结果可复制：请先执行请求。", "warn");
      return;
    }
    copyText(text).then(function () {
      if (statusNode) {
        statusNode.textContent = "已复制完整结果 JSON 到剪贴板。";
      }
      setAuthoringStatus("已复制 authoring 结果 JSON。", "ok");
    }).catch(function (err) {
      var message = err && err.message ? err.message : String(err);
      if (statusNode) {
        statusNode.textContent = "复制失败：" + message + "（可改用「导出结果 JSON」）。";
      }
      setAuthoringStatus("复制 authoring 结果失败：" + message, "warn");
    });
  }

  function renderAuthoringPanel() {
    authoringEnsureOps();
    renderAuthoringControls();
    var summary = byId("authoringResultSummary");
    var jsonNode = byId("authoringResultJson");
    var metaNode = byId("authoringResultMeta");
    if (!state.authoring.lastResult && !state.authoring.lastError) {
      if (summary) {
        clear(summary);
        summary.appendChild(el("p", {
          className: "visual-empty authoring-empty",
          text: "尚未执行请求：当前没有结果。选择模块/操作或预设后点击「校验并执行」。"
        }));
      }
      if (jsonNode) {
        jsonNode.textContent = "";
      }
      if (metaNode) {
        metaNode.textContent = "尚未执行请求";
      }
    } else if (state.authoring.lastResult && summary && !summary.firstChild) {
      renderAuthoringResult(state.authoring.lastResult);
    }
  }

  function bindAuthoringEvents() {
    authoringOn("authoringModule", "change", function () {
      var select = byId("authoringModule");
      state.authoring.module = select
        ? String(select.value || "project") : "project";
      authoringNormalizeSelection();
      saveAuthoringPrefs();
      renderAuthoringControls();
      authoringMaybeUpdateTemplate();
      var label = M && M.authoringModuleLabel
        ? M.authoringModuleLabel(state.authoring.module)
        : state.authoring.module;
      setAuthoringStatus("模块已切换为 " + label + " · " +
        state.authoring.op + "：文本框为空或为旧模板时已更新模板。", "");
    });
    authoringOn("authoringOp", "change", function () {
      var select = byId("authoringOp");
      state.authoring.op = select ? String(select.value || "") : "";
      if (!state.authoring.op) {
        authoringNormalizeSelection();
      }
      saveAuthoringPrefs();
      renderAuthoringControls();
      authoringMaybeUpdateTemplate();
      setAuthoringStatus("操作已切换为 " + state.authoring.op +
        "：文本框为空或为旧模板时已更新模板。", "");
    });
    authoringOn("authoringRequestJson", "input", function () {
      authoringSetParseError("");
    });
    authoringOn("authoringRequestFile", "change", function () {
      var input = byId("authoringRequestFile");
      var files = input && input.files ? input.files : [];
      var file = files.length ? files[0] : null;
      if (input) {
        input.value = "";
      }
      if (!file) {
        return;
      }
      readFileText(file).then(function (text) {
        var body = String(text || "");
        var node = byId("authoringRequestJson");
        if (node) {
          node.value = body;
        }
        state.authoring.templateText = "";
        authoringSetParseError("");
        setAuthoringStatus("已读取请求文件 " +
          String(file.name || "request.json") +
          "：点击「校验并执行」发送纯 JSON 只读请求。", "");
      }).catch(function (err) {
        var message = "读取请求 JSON 文件失败：" +
          (err && err.message ? err.message : String(err));
        authoringSetParseError(message);
        setAuthoringStatus(message, "error");
      });
    });
    authoringOn("authoringRequestApply", "click", function () {
      requestAuthoring();
    });
    authoringOn("authoringRequestClear", "click", function () {
      var node = byId("authoringRequestJson");
      if (node) {
        node.value = "";
      }
      state.authoring.templateText = "";
      authoringSetParseError("");
      setAuthoringStatus("已清空请求 JSON：可重新选择预设、载入文件或粘贴请求。", "");
    });
    authoringOn("authoringResultExport", "click", authoringExportResult);
    authoringOn("authoringResultCopy", "click", authoringCopyResult);
  }

  /* ------------------------------------------------------------------ *
   * 元信息、标签页与初始化
   * ------------------------------------------------------------------ */

  function renderAll() {
    renderProjectInfo();
    renderForm();
    renderResources();
    renderHistoryInfo();
    renderHistoryList();
    renderDraftDiff();
    renderExportPanel();
    renderSectionRooms();
    renderCliHandoff();
    updateDirty();
    updateSaveButton();
  }

  function selectTab(name, focusTab) {
    if (TAB_ORDER.indexOf(name) < 0) {
      name = "project";
    }
    state.activeTab = name;
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[role="tab"][data-tab]'));
    tabs.forEach(function (tab) {
      var selected = tab.getAttribute("data-tab") === name;
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.setAttribute("tabindex", selected ? "0" : "-1");
    });
    TAB_ORDER.forEach(function (tabName) {
      var panel = byId("panel-" + tabName);
      if (panel) {
        panel.hidden = tabName !== name;
      }
    });
    if (focusTab) {
      var activeTab = byId("tab-" + name);
      if (activeTab) {
        try {
          activeTab.focus({preventScroll: true});
        } catch (err) {
          activeTab.focus();
        }
      }
    }
    if (name === "resources") {
      renderResources();
    } else if (name === "history") {
      renderHistoryInfo();
      renderHistoryList();
      renderDraftDiff();
    } else if (name === "export") {
      if (state.model && !state.latestExport && !state.exportPending) {
        scheduleExportPreview(true);
      }
      renderExportPanel();
      renderCliHandoff();
    } else if (name === "form") {
      renderForm();
    } else if (name === "visual") {
      renderVisualPanel();
    } else if (name === "authoring") {
      renderAuthoringPanel();
    }
  }

  function refreshProjectFiles() {
    return apiJson("GET", "/api/project").then(function (project) {
      if (project && project.mode) {
        state.project.mode = project.mode;
      }
      if (project && project.active !== undefined) {
        state.project.active = project.active;
      }
      state.projectFiles = project && Array.isArray(project.files) ? project.files : [];
      renderProjectFiles();
      renderProjectInfo();
      return project;
    });
  }

  function bootstrapAfterMeta() {
    var mode = state.project.mode;
    if (mode === "demo") {
      loadDemoModel();
      return Promise.resolve();
    }
    var files = state.projectFiles || [];
    var name = state.project.active || state.project.name ||
      (files.length ? files[0].name : null);
    if (name) {
      return openServerFile(name);
    }
    setStatus("已连接 " + (state.project.target || "工程") +
      "，但未发现可自动打开的文件；请选择工程文件或打开本地 YAML。", "warn");
    return Promise.resolve();
  }

  function loadMeta() {
    setStatus("正在读取工作台信息…", "");
    apiJson("GET", "/api/meta").then(function (meta) {
      state.meta = meta;
      state.project = normalizeProject(meta.project);
      authoringApplyMeta(meta);
      renderMeta();
      renderProjectInfo();
      return refreshProjectFiles().then(function () {
        return bootstrapAfterMeta();
      });
    }).catch(function (err) {
      showNetworkError("读取工作台信息失败（请确认本地服务仍在运行）", err);
    });
  }

  function bindTopFields() {
    var patch = byId("fieldPatchId");
    if (patch) {
      patch.addEventListener("input", function () {
        if (!canEdit()) {
          return;
        }
        applyValueEdit("patch_id", patch.value, "编辑 patch_id", "patch_id", patch);
      });
    }
    var flag = byId("fieldFlagId");
    if (flag) {
      flag.addEventListener("input", function () {
        if (!canEdit()) {
          return;
        }
        var parsed = parseInteger(flag.value);
        if (!parsed.valid) {
          flag.setAttribute("aria-invalid", "true");
          return;
        }
        applyValueEdit("flag_id", parsed.empty ? undefined : parsed.value,
          "编辑 flag_id", "flag_id", flag);
      });
    }
    var cjk = byId("fieldCjk");
    if (cjk) {
      cjk.addEventListener("change", function () {
        if (!canEdit()) {
          cjk.checked = !!(state.model && state.model.cjk);
          return;
        }
        applyValueEdit("cjk", cjk.checked, "切换 cjk", "cjk", cjk);
      });
    }
  }

  function bindTabs() {
    var tabs = Array.prototype.slice.call(document.querySelectorAll('[role="tab"][data-tab]'));
    tabs.forEach(function (tab, index) {
      tab.addEventListener("click", function () {
        selectTab(tab.getAttribute("data-tab"), false);
      });
      tab.addEventListener("keydown", function (ev) {
        var key = ev.key;
        var next = null;
        if (key === "ArrowRight") {
          next = (index + 1) % tabs.length;
        } else if (key === "ArrowLeft") {
          next = (index - 1 + tabs.length) % tabs.length;
        } else if (key === "Home") {
          next = 0;
        } else if (key === "End") {
          next = tabs.length - 1;
        }
        if (next !== null) {
          ev.preventDefault();
          selectTab(tabs[next].getAttribute("data-tab"), true);
        }
      });
    });
  }

  function bindEvents() {
    bindTabs();
    bindTopFields();
    bindVisualEvents();
    bindAuthoringEvents();
    var openInput = byId("openFileInput");
    if (openInput) {
      openInput.addEventListener("change", function () {
        var files = openInput.files;
        var file = files && files.length ? files[0] : null;
        openInput.value = "";
        if (file) {
          loadLocalFile(file);
        }
      });
    }
    var demoButton = byId("demoButton");
    if (demoButton) {
      demoButton.addEventListener("click", loadDemoModel);
    }
    var validateButton = byId("validateButton");
    if (validateButton) {
      validateButton.addEventListener("click", function () {
        validateDraft(false);
      });
    }
    var validateDraftButton = byId("validateDraftButton");
    if (validateDraftButton) {
      validateDraftButton.addEventListener("click", function () {
        validateDraft(false);
      });
    }
    var loadDraftButton = byId("loadDraftButton");
    if (loadDraftButton) {
      loadDraftButton.addEventListener("click", function () {
        validateDraft(true);
      });
    }
    var saveButton = byId("saveButton");
    if (saveButton) {
      saveButton.addEventListener("click", saveCurrent);
    }
    var downloadMigration = byId("downloadMigration");
    if (downloadMigration) {
      downloadMigration.addEventListener("click", function () {
        if (!state.migrationText) {
          setStatus("当前没有可下载的 v1→v2 迁移预览。", "warn");
          return;
        }
        downloadText("deterline_v1_migration.yaml", state.migrationText,
          "application/yaml;charset=utf-8");
        setStatus("已下载 v1→v2 迁移预览。", "ok");
      });
    }
    var addRoomButton = byId("addRoomButton");
    if (addRoomButton) {
      addRoomButton.addEventListener("click", addRoom);
    }
    var addNpcButton = byId("addNpcButton");
    if (addNpcButton) {
      addNpcButton.addEventListener("click", addNpc);
    }
    var addDoorButton = byId("addDoorButton");
    if (addDoorButton) {
      addDoorButton.addEventListener("click", addDoor);
    }
    var addOrderButton = byId("addOrderButton");
    if (addOrderButton) {
      addOrderButton.addEventListener("click", function () {
        var select = byId("orderAddSelect");
        if (select && select.value) {
          addOrderRef(select.value);
        }
      });
    }
    var addStatesButton = byId("addStatesMachineButton");
    if (addStatesButton) {
      addStatesButton.addEventListener("click", addStatesMachine);
    }
    var addStateButton = byId("addStateButton");
    if (addStateButton) {
      addStateButton.addEventListener("click", addState);
    }
    var removeStatesButton = byId("removeStatesButton");
    if (removeStatesButton) {
      removeStatesButton.addEventListener("click", removeStatesMachine);
    }
    var persistence = byId("statesPersistence");
    if (persistence) {
      persistence.addEventListener("change", function () {
        if (!canEdit() || !state.model.states) {
          persistence.value = state.model && state.model.states
            ? (state.model.states.persistence || "session") : "session";
          return;
        }
        var value = persistence.value;
        if (state.model.states.persistence === value) {
          return;
        }
        applyEdit("切换 states.persistence", function (draft) {
          if (draft.states && typeof draft.states === "object") {
            draft.states.persistence = value;
          }
        });
      });
    }
    var initial = byId("statesInitial");
    if (initial) {
      initial.addEventListener("change", function () {
        if (!canEdit() || !state.model.states) {
          return;
        }
        var value = initial.value;
        if (!value || state.model.states.initial === value) {
          return;
        }
        applyEdit("切换 states.initial", function (draft) {
          if (draft.states && typeof draft.states === "object") {
            draft.states.initial = value;
          }
        });
      });
    }
    var resourceSearch = byId("resourceSearch");
    if (resourceSearch) {
      resourceSearch.addEventListener("input", function () {
        state.resources.query = resourceSearch.value;
        state.resources.page = 1;
        renderResources();
      });
    }
    var resourceFilter = byId("resourceTypeFilter");
    if (resourceFilter) {
      resourceFilter.addEventListener("change", function () {
        state.resources.type = resourceFilter.value;
        state.resources.page = 1;
        renderResources();
      });
    }
    var resourcePrev = byId("resourcePrev");
    if (resourcePrev) {
      resourcePrev.addEventListener("click", function () {
        if (state.resources.page > 1) {
          state.resources.page -= 1;
          renderResources();
        }
      });
    }
    var resourceNext = byId("resourceNext");
    if (resourceNext) {
      resourceNext.addEventListener("click", function () {
        var pageData = state.resources.pageData;
        if (pageData && pageData.hasNext) {
          state.resources.page += 1;
          renderResources();
        }
      });
    }
    var undoButton = byId("undoButton");
    if (undoButton) {
      undoButton.addEventListener("click", undoEdit);
    }
    var redoButton = byId("redoButton");
    if (redoButton) {
      redoButton.addEventListener("click", redoEdit);
    }
    var downloadExport = byId("downloadExport");
    if (downloadExport) {
      downloadExport.addEventListener("click", handleDownloadExport);
    }
    var copyExport = byId("copyExport");
    if (copyExport) {
      copyExport.addEventListener("click", handleCopyExport);
    }
    var copyCli = byId("copyCli");
    if (copyCli) {
      copyCli.addEventListener("click", copyCliCommands);
    }
    var buildSection = byId("buildSectionButton");
    if (buildSection) {
      buildSection.addEventListener("click", buildSectionPreview);
    }
    var downloadSection = byId("downloadSection");
    if (downloadSection) {
      downloadSection.addEventListener("click", function () {
        if (!state.sectionText) {
          setStatus("尚未生成可下载的章节子集。", "warn");
          return;
        }
        var base = safeFileBase(state.model && state.model.patch_id) || "section";
        downloadText(base + "_section.yaml", state.sectionText,
          "application/yaml;charset=utf-8");
        setStatus("已下载章节子集 YAML。", "ok");
      });
    }
    var exportSessionButton = byId("exportSessionButton");
    if (exportSessionButton) {
      exportSessionButton.addEventListener("click", exportSession);
    }
    var importSessionInput = byId("importSessionInput");
    if (importSessionInput) {
      importSessionInput.addEventListener("change", function () {
        var files = importSessionInput.files;
        var file = files && files.length ? files[0] : null;
        importSessionInput.value = "";
        if (file) {
          importSessionFile(file);
        }
      });
    }
    var receiptInput = byId("receiptInput");
    if (receiptInput) {
      receiptInput.addEventListener("change", function () {
        var files = Array.prototype.slice.call(receiptInput.files || []);
        receiptInput.value = "";
        if (files.length) {
          handleReceiptFiles(files);
        }
      });
    }
    var keepDraft = byId("keepDraftButton");
    if (keepDraft) {
      keepDraft.addEventListener("click", keepDraftOnConflict);
    }
    var loadServer = byId("loadServerButton");
    if (loadServer) {
      loadServer.addEventListener("click", loadServerOnConflict);
    }
    document.addEventListener("keydown", function (ev) {
      if (!(ev.ctrlKey || ev.metaKey)) {
        return;
      }
      var key = String(ev.key || "").toLowerCase();
      if (key !== "z" && key !== "y") {
        return;
      }
      var target = ev.target;
      var tag = target && target.tagName ? String(target.tagName).toUpperCase() : "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" ||
          (target && target.isContentEditable)) {
        return;
      }
      if (key === "y" || (key === "z" && ev.shiftKey)) {
        ev.preventDefault();
        redoEdit();
      } else {
        ev.preventDefault();
        undoEdit();
      }
    });
  }

  function init() {
    if (!M) {
      setStatus("模型层 /static/model.js 未加载，工作台无法初始化。", "error");
      return;
    }
    bindEvents();
    loadVisualPrefs();
    selectTab("project", false);
    loadAuthoringPrefs();
    updateDirty();
    renderHistoryInfo();
    renderHistoryList();
    loadMeta();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  root.DeterlineApp = {
    getState: function () {
      return state;
    },
    applyEdit: applyEdit,
    undo: undoEdit,
    redo: redoEdit,
    validateDraft: validateDraft,
    save: saveCurrent,
    loadDemo: loadDemoModel
  };

})(typeof window !== "undefined" ? window : globalThis);
