/* Deterline 作者工作台 · 浏览器交互层（原生 JS，无框架、无 CDN）。
 * 依赖：window.DeterlineModel（/static/model.js）与本机 /api/*。
 * 所有写入 DOM 的文本一律走 textContent / createTextNode，避免 HTML 注入。 */
(function (root) {
  "use strict";

  var M = root.DeterlineModel;
  var V1_SCHEMA = "deterline.storyline/v1";
  var V2_SCHEMA = "deterline.storyline/v2";
  var PAGE_SIZE = 3;
  var TAB_ORDER = ["project", "form", "resources", "history", "export"];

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
    receipts: []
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
    selectTab("project", false);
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
