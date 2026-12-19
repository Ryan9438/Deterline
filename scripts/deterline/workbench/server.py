"""作者工作台本地 HTTP 服务（D02）。

安全边界：
- 仅绑定 127.0.0.1（本机回环）；异常网络请求不外发。
- 静态资源白名单（index.html/style.css/model.js/app.js），其余 404 JSON。
- 请求体上限 2MB；路径遍历一律 400 拒绝；demo 模式禁止写盘。
- file 模式只能访问打开的那个文件；project 模式仅允许根目录一层普通文件名
  （拒绝 /、\\、..、隐藏点开头）。
- 写回复用 transactions.write_many：已有文件带 baseline 校验，新建文件用
  baseline=None 强制提交期目标不存在（均经符号链接防线 / 备份 / journal）。
- 不调用 UTMT、不启动游戏；导出只生成 YAML 与 CLI 交接命令文本。
"""

import hashlib
import json
import stat
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .. import authoring, errors, storyline, transactions, visual
from ..storyline import projection
from . import core

MAX_BODY = 2 * 1024 * 1024
DEFAULT_PORT = 8765
MAX_VISUAL_NESTING_DEPTH = 8
MODEL_KINDS = ("route", "room", "session", "text")
WORKBENCH_HEADER = "X-Deterline-Workbench"
ASSET_DIR_NAME = "workbench_assets"
STATIC_FILES = {
    "index.html": "text/html; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "model.js": "application/javascript; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
}


def _reject_json_constant(_token):
    """严格 JSON：拒绝 NaN / Infinity / -Infinity 常量。"""
    raise ValueError("JSON 不接受非有限数值常量")


def _tool_version() -> str:
    return sys.modules[__package__.split(".")[0]].__version__


def _validate_name(name) -> str:
    if not isinstance(name, str) or not name:
        raise errors.ValidationError("缺少文件名 name")
    if (name.startswith(".") or name in (".", "..")
            or "/" in name or "\\" in name or ".." in name):
        raise errors.ValidationError(
            f"非法文件名 {name!r}：只允许工程根目录一层的普通文件名"
            "（拒绝 /、\\、..、隐藏点开头）")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise errors.ValidationError(f"非法文件名 {name!r}：包含控制字符")
    return name


class WorkbenchState:
    """工作台运行态：demo / file / project。"""

    def __init__(self, target=None):
        self.mode = "demo"
        self.target = None
        self.root = None
        self.active = None
        if target is not None:
            p = Path(target).expanduser()
            if not p.exists():
                raise errors.NotFoundError(f"工作台目标不存在: {p}")
            if p.is_file():
                self.mode = "file"
                self.root = p
                self.target = p
                self.active = p.name
            elif p.is_dir():
                self.mode = "project"
                self.root = p
                self.target = p
                self.active = None
            else:
                raise errors.NotFoundError(
                    f"工作台目标既不是文件也不是目录: {p}")

    def describe(self) -> dict:
        return {
            "mode": self.mode,
            "target": str(self.target) if self.target is not None else None,
            "name": self.active,
            "active": self.active,
            "writable": self.mode != "demo",
        }

    def list_files(self) -> list:
        if self.mode == "demo":
            return []
        if self.mode == "file":
            entry = self._entry(self.root)
            return [entry] if entry is not None else []
        out = []
        try:
            children = sorted(self.root.iterdir(), key=lambda p: p.name)
        except OSError:
            return []
        for child in children:
            if child.name.startswith("."):
                continue
            if child.is_symlink():
                continue
            entry = self._entry(child)
            if entry is not None:
                out.append(entry)
        return out

    @staticmethod
    def _entry(path: Path):
        try:
            st = path.lstat()
        except OSError:
            return None
        if not stat.S_ISREG(st.st_mode):
            return None
        return {"name": path.name, "size": st.st_size, "mtime": st.st_mtime}

    def read_file(self, name=None) -> dict:
        if self.mode == "demo":
            raise PermissionError("demo 模式不读取本地文件")
        name, path = self._resolve_read(name)
        data = path.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise errors.ValidationError(
                f"{name} 不是 UTF-8 文本: {exc}") from exc
        digest = hashlib.sha256(data).hexdigest()
        self.active = name
        return {"name": name, "sha256": digest, "text": text}

    def write_target(self, name=None):
        if self.mode == "demo":
            raise PermissionError("demo 模式禁止写盘")
        name = self._resolve_write_name(name)
        if self.mode == "file":
            path = self.root
            if path.is_symlink():
                raise errors.ValidationError(
                    f"目标是符号链接，拒绝写入: {path}")
            return name, path
        path = self.root / name
        if path.is_symlink():
            raise errors.ValidationError(
                f"目标是符号链接，拒绝写入: {name}")
        if path.exists() and not path.is_file():
            raise errors.ValidationError(f"目标不是普通文件: {name}")
        try:
            if path.parent.resolve() != self.root.resolve():
                raise errors.ValidationError(
                    f"目标越出工程根目录: {name}")
        except OSError as exc:
            raise errors.ValidationError(f"目标路径不可解析: {name}: {exc}")
        return name, path

    def _resolve_name(self, name):
        if self.mode == "file":
            if name is None:
                return self.root.name
        if name is None:
            raise errors.ValidationError("缺少文件名 name")
        return _validate_name(name)

    def _resolve_read(self, name=None):
        name = self._resolve_name(name)
        if self.mode == "file":
            if name != self.root.name:
                raise PermissionError(
                    f"file 模式只能访问已打开文件 {self.root.name!r}（收到 {name!r}）")
            if self.root.is_symlink():
                raise errors.ValidationError(
                    f"符号链接不支持读取: {self.root.name}")
            if not self.root.is_file():
                raise errors.NotFoundError(f"文件不存在: {name}")
            return name, self.root
        path = self.root / name
        if path.is_symlink():
            raise errors.ValidationError(
                f"符号链接不支持读取: {name}")
        try:
            if path.parent.resolve() != self.root.resolve():
                raise errors.ValidationError(f"目标越出工程根目录: {name}")
        except OSError as exc:
            raise errors.ValidationError(f"目标路径不可解析: {name}: {exc}")
        if not path.exists():
            raise errors.NotFoundError(f"文件不存在: {name}")
        if not path.is_file():
            raise errors.ValidationError(f"目标不是普通文件: {name}")
        return name, path

    def _resolve_write_name(self, name):
        if self.mode == "file":
            if name is None:
                return self.root.name
        if name is None:
            raise errors.ValidationError("缺少文件名 name")
        name = _validate_name(name)
        if self.mode == "file" and name != self.root.name:
            raise PermissionError(
                f"file 模式只能写回已打开文件 {self.root.name!r}（收到 {name!r}）")
        return name


_DEFAULT_ERROR_CODES = {
    400: "invalid_request",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "invalid_request",
    500: "internal",
    501: "method_not_allowed",
}


class _HttpError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code or _DEFAULT_ERROR_CODES.get(status, "error")


def _fields_meta() -> dict:
    v2_npc = sorted(storyline.V2_NPC_FIELDS)
    v2_door = sorted(storyline.V2_DOOR_FIELDS)
    v2_state = sorted(storyline.V2_STATE_FIELDS)
    v2_state_enter = sorted(storyline.V2_STATE_ENTER_FIELDS)
    return {
        "v2_top": sorted(storyline.V2_TOP_FIELDS),
        "v2_npc": v2_npc,
        "v2_door": v2_door,
        "v2_state": v2_state,
        "v2_state_enter": v2_state_enter,
        "v1_top": sorted(storyline.TOP_FIELDS),
        "v1_npc": sorted(storyline.NPC_FIELDS),
        # 兼容简写键（同一来源常量；浏览器与测试均可直接取用）
        "npc": list(v2_npc),
        "door": list(v2_door),
        "state": list(v2_state),
        "state_enter": list(v2_state_enter),
    }


def _limits_meta() -> dict:
    return {
        "v2_flag_range": list(storyline.V2_FLAG_RANGE),
        "v1_flag_range": list(storyline.FLAG_RANGE),
        "session_carriers": sorted(projection.SESSION_CARRIER_FLAGS),
        "npc_prompt_max_lines": storyline.NPC_PROMPT_MAX_LINES,
        "patch_id_pattern": storyline.PATCH_ID_RE.pattern,
        "state_id_pattern": storyline.V2_STATE_ID_RE.pattern,
        "state_reserved_ids": sorted(storyline.V2_STATE_RESERVED_IDS),
        "order_kinds": sorted(storyline.V2_ORDER_KINDS),
        "state_persistence": sorted(storyline.V2_STATE_PERSISTENCE),
    }


def _meta_payload(state: WorkbenchState) -> dict:
    return {
        "schema": core.META_SCHEMA,
        "session_schema": core.SESSION_SCHEMA,
        "tool_version": _tool_version(),
        "formats": core.supported_formats(),
        "fields": _fields_meta(),
        "limits": _limits_meta(),
        "demo_model": core.DEMO_MODEL,
        "demo_text": core.DEMO_TEXT,
        "resource_catalog": core.RESOURCE_CATALOG,
        "visual": {
            "schema": visual.VISUAL_SCHEMA,
            "request_schema": visual.REQUEST_SCHEMA,
            "bundle_schema": visual.BUNDLE_SCHEMA,
            "kinds": list(visual.REQUEST_KINDS),
            "views": list(visual.VIEW_KINDS),
        },
        "authoring": {
            "schema": authoring.REQUEST_SCHEMA,
            "modules": list(authoring.MODULES),
            "ops": authoring.supported_ops(),
            "counts": {m: len(ops) for m, ops in authoring.OPS_BY_MODULE.items()},
            "total_ops": sum(len(o) for o in authoring.OPS_BY_MODULE.values()),
            "endpoint": "/api/authoring",
            "read_only": True,
            "prefs_storage_key": "deterline.workbench.authoring.v1",
        },
        "project": state.describe(),
        "requirements": {
            "utmt": (
                "工作台不调用 UTMT、不启动游戏：页面只做模型编辑、同源校验、"
                "导出 YAML 与生成前台 CLI 命令文本；真正的构建/应用需在前台用 "
                "storyline-plan/build/apply 并自行准备 UTMT 环境。"),
            "cjk": (
                "cjk: true 的定义在构建时需要中文字体管线（Pillow + numpy 与"
                "字体构建工具）；工作台不执行构建，仅提示要求并原样保留文本。"),
            "workbench": (
                "纯标准库本地 HTTP 服务，仅绑定 127.0.0.1（localhost）；无外部"
                "网络请求；静态资源白名单；写回仅支持通过 --value 打开的文件"
                "或工程根目录一层普通文件，并复用事务层备份/journal。"),
        },
    }


def _asset_path(name: str):
    return (resources.files("deterline") / ASSET_DIR_NAME / name)


def _serialize_visual_model(model) -> str:
    """model → 同源校验通过的 v2 定义文本（visual 请求替换用）。"""
    try:
        try:
            text = core.serialize_definition(model)
        except errors.ValidationError as exc:
            message = str(exc)
            code = getattr(exc, "code", None) \
                or core._classify_message(message) or "validation"
            err = errors.ValidationError(message)
            err.code = code
            raise err from None
        result = core.validate_definition(text)
        if not result.get("ok"):
            errors_list = result.get("errors") or []
            first = errors_list[0] if errors_list else {}
            message = first.get("message") or "模型未通过同源校验"
            code = first.get("code") or result.get("stage") or "validation"
            err = errors.ValidationError(message)
            err.code = code
            raise err
        if result.get("read_only") or result.get("version") == "v1":
            err = errors.ValidationError(
                "visual 仅支持 v2 定义模型（v1 只读且没有 doors/states 图；"
                "请先迁移为 v2）")
            err.code = "read_only"
            raise err
        return text
    except RecursionError:
        err = errors.ValidationError(
            "模型嵌套过深（结构层级超过限制），拒绝序列化/校验")
        err.code = "shape"
        raise err from None
    except MemoryError:
        err = errors.ValidationError("模型过大，无法序列化/校验")
        err.code = "shape"
        raise err from None


def _materialize_visual_request(payload, default_text=None, depth=0):
    """把 visual 请求中的工作台 model 替换为 defn_text（有界递归 bundle）。

    - model 仅适用于 route/room/session/text 与 bundle 顶层：
      * 前四种 kind 带 model：序列化为 defn_text 并移除 model；
      * bundle 顶层带 model：序列化后作为子请求的 default_text（不给
        bundle 顶层注入 defn_text）；
      * diff/receipt（或未知 kind，含 bundle 子请求）带 model：明确拒绝，
        避免注入 defn_text 退化成“未知顶层字段”错误。
    - model 与 defn_text 互斥（同时出现明确拒绝，不静默覆盖；优先于 kind
      检查）。
    - 顶层 default_text 仅在子请求既无 model 又无 defn_text 且 kind 为
      route/room/session/text 时注入。
    - 显式深度上限防止深层 bundle/JSON 触发 RecursionError。
    """
    if not isinstance(payload, dict):
        return payload
    if depth > MAX_VISUAL_NESTING_DEPTH:
        raise errors.ValidationError(
            f"visual 请求嵌套过深（bundle 超过 {MAX_VISUAL_NESTING_DEPTH} 层），"
            "已拒绝")
    out = dict(payload)
    kind = out.get("kind")
    has_model = "model" in out
    has_defn_text = "defn_text" in out
    if has_model and has_defn_text:
        raise errors.ValidationError(
            "visual 请求同时包含 model 与 defn_text——只能给一个"
            "（或由前端只发 model）")
    if has_model:
        if kind not in MODEL_KINDS and kind != "bundle":
            kind_label = (
                kind if isinstance(kind, str) and kind else "<unknown>")
            raise errors.ValidationError(
                f"visual {kind_label} 请求不使用 model（仅 "
                "route/room/session/text 与 bundle 顶层可带 model）")
        text = _serialize_visual_model(out.get("model"))
        out.pop("model")
        if kind == "bundle":
            default_text = text
        else:
            out["defn_text"] = text
    elif (default_text is not None
          and kind in MODEL_KINDS
          and not has_defn_text):
        out["defn_text"] = default_text
    if kind == "bundle":
        requests = out.get("requests")
        if isinstance(requests, list):
            out["requests"] = [
                _materialize_visual_request(
                    child, default_text, depth=depth + 1)
                if isinstance(child, dict) else child
                for child in requests
            ]
    return out


class WorkbenchHandler(BaseHTTPRequestHandler):
    server_version = "DeterlineWorkbench/1.0"

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        return

    # -- response helpers ---------------------------------------------------

    def _common_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")

    def _send_json(self, status: int, payload: dict, *, send_body: bool = True):
        try:
            body = json.dumps(
                payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError, RecursionError):
            # 响应序列化失败（如非有限浮点/不可序列化对象）：返回统一错误体，
            # 不把内部异常堆栈或非法字面量写进响应。
            status = 500
            body = json.dumps({
                "ok": False,
                "error": "响应序列化失败（包含非有限数值或不可序列化内容）",
                "code": "internal",
            }, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._common_headers()
        self.end_headers()
        if not send_body:
            return
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_http_error(self, exc: _HttpError, *, send_body: bool = True):
        self._send_json(
            exc.status,
            {"ok": False, "error": str(exc), "code": exc.code},
            send_body=send_body,
        )

    def _send_internal_error(self, exc: Exception, *, send_body: bool = True):
        self._send_json(
            500,
            {"ok": False, "error": f"内部错误: {exc}", "code": "internal"},
            send_body=send_body,
        )

    def _send_bytes(self, status: int, content_type: str, body: bytes):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._common_headers()
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # -- request helpers ----------------------------------------------------

    def _state(self) -> WorkbenchState:
        state = getattr(self.server, "workbench_state", None)
        if state is None:
            state = WorkbenchState(None)
            self.server.workbench_state = state
        return state

    def _query_name(self):
        query = urlsplit(self.path).query
        values = parse_qs(query, keep_blank_values=True).get("name")
        if not values:
            return None
        return values[0]

    def _read_body(self) -> bytes:
        header = self.headers.get("Content-Length")
        if header is None:
            return b""
        try:
            length = int(header)
        except (TypeError, ValueError):
            raise _HttpError(
                400, "Content-Length 不合法", code="invalid_content_length")
        if length < 0:
            raise _HttpError(
                400, "Content-Length 不合法", code="invalid_content_length")
        if length > MAX_BODY:
            raise _HttpError(
                413, "请求体超过 2MB 上限", code="body_too_large")
        data = self.rfile.read(length)
        if len(data) != length:
            raise _HttpError(
                400, "请求体不完整", code="incomplete_body")
        return data

    def _read_json(self) -> dict:
        raw = self._read_body()
        if not raw:
            raise _HttpError(400, "请求体不能为空", code="invalid_json")
        try:
            data = json.loads(
                raw.decode("utf-8"), parse_constant=_reject_json_constant)
        except RecursionError:
            raise _HttpError(
                400, "JSON 嵌套过深或格式非法", code="invalid_json")
        except (UnicodeDecodeError, ValueError):
            raise _HttpError(
                400, "请求体不是合法 JSON（不接受非有限数值常量）",
                code="invalid_json")
        if not isinstance(data, dict):
            raise _HttpError(
                400, "请求体必须是 JSON 对象", code="invalid_request")
        return data

    def _reject_traversal(self):
        raw_path = urlsplit(self.path).path
        decoded = unquote(raw_path)
        if "\x00" in decoded or "\\" in decoded or ".." in decoded:
            raise _HttpError(400, "路径遍历或非法路径被拒绝")

    def _bound_port(self):
        try:
            return self.server.server_address[1]
        except (AttributeError, IndexError, TypeError):
            return None

    def _host_header_allowed(self, raw) -> bool:
        if not isinstance(raw, str):
            return False
        host = raw.strip()
        if not host or any(ch in host for ch in ("/", "\\", "@", "?", "#", " ")):
            return False
        try:
            parsed = urlsplit("//" + host)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        if parsed.path or parsed.query or parsed.fragment:
            return False
        if hostname not in ("127.0.0.1", "localhost"):
            return False
        bound_port = self._bound_port()
        if port is None:
            # Host 缺省端口等价 HTTP 默认端口 80；仅绑定 80 时允许
            return bound_port == 80
        return port == bound_port

    def _origin_header_allowed(self, raw) -> bool:
        if not isinstance(raw, str):
            return False
        origin = raw.strip()
        if not origin or origin.lower() == "null":
            return False
        try:
            parsed = urlsplit(origin)
            port = parsed.port
        except ValueError:
            return False
        if parsed.scheme not in ("http", "https"):
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        if parsed.hostname not in ("127.0.0.1", "localhost"):
            return False
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            return False
        bound_port = self._bound_port()
        if port is not None:
            return port == bound_port
        # Origin 缺省端口按协议默认端口判断：http=80，https=443
        default_port = 80 if parsed.scheme == "http" else 443
        return bound_port == default_port

    def _validate_request_origin(self):
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or not self._host_header_allowed(hosts[0]):
            raise _HttpError(
                403,
                "Host 头必须是本机回环（127.0.0.1 或 localhost）；缺省端口仅"
                "绑定 80 时允许，显式端口须与工作台端口一致，已拒绝",
                code="invalid_host")
        origins = self.headers.get_all("Origin") or []
        for raw in origins:
            if not self._origin_header_allowed(raw):
                raise _HttpError(
                    403,
                    "Origin 头必须是本机回环来源；http 缺省端口须绑定 80、"
                    "https 缺省端口须绑定 443，显式端口须与工作台一致，已拒绝",
                    code="invalid_origin")

    # -- dispatch -----------------------------------------------------------

    def do_GET(self):
        self._dispatch_get()

    def do_POST(self):
        self._dispatch_post()

    def do_PUT(self):
        self._dispatch_not_allowed("PUT")

    def do_DELETE(self):
        self._dispatch_not_allowed("DELETE")

    def do_OPTIONS(self):
        self._dispatch_not_allowed("OPTIONS")

    def do_PATCH(self):
        self._dispatch_not_allowed("PATCH")

    def do_HEAD(self):
        self._dispatch_not_allowed("HEAD")

    def do_TRACE(self):
        self._dispatch_not_allowed("TRACE")

    def do_CONNECT(self):
        self._dispatch_not_allowed("CONNECT")

    def send_error(self, code, message=None, explain=None):
        # 未知方法由 BaseHTTPRequestHandler 落到 send_error(501)；统一转为
        # 405 JSON，并同样先做 Host/Origin 校验（不返回 HTML 错误页）。
        if code == 501:
            method = str(getattr(self, "command", None) or "UNKNOWN")
            self._dispatch_not_allowed(method)
            return
        super().send_error(code, message=message, explain=explain)

    def _dispatch_not_allowed(self, method: str):
        send_body = method != "HEAD"
        try:
            self._validate_request_origin()
            self._reject_traversal()
        except _HttpError as exc:
            self._send_http_error(exc, send_body=send_body)
            return
        except Exception as exc:
            self._send_internal_error(exc, send_body=send_body)
            return
        self._send_json(405, {
            "ok": False,
            "error": f"方法不允许: {method}（工作台仅支持 GET 与 POST）",
            "code": "method_not_allowed",
        }, send_body=send_body)

    def _dispatch_get(self):
        try:
            self._validate_request_origin()
            self._reject_traversal()
            state = self._state()
            raw_path = urlsplit(self.path).path
            if raw_path in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if raw_path.startswith("/static/"):
                name = raw_path[len("/static/"):]
                if name not in STATIC_FILES:
                    raise _HttpError(404, "静态资源不存在（白名单外拒绝）")
                self._serve_static(name)
                return
            if raw_path == "/api/meta":
                self._send_json(200, _meta_payload(state))
                return
            if raw_path == "/api/project":
                self._send_json(200, {
                    "ok": True,
                    "mode": state.mode,
                    "files": state.list_files(),
                    "active": state.active,
                })
                return
            if raw_path == "/api/demo":
                self._send_json(200, {"ok": True, "text": core.DEMO_TEXT})
                return
            if raw_path == "/api/file":
                self._handle_file_get(state)
                return
            raise _HttpError(404, "未知路径")
        except _HttpError as exc:
            self._send_http_error(exc)
        except Exception as exc:  # 防御：绝不让异常打穿连接
            self._send_internal_error(exc)

    def _dispatch_post(self):
        try:
            self._validate_request_origin()
            self._reject_traversal()
            state = self._state()
            raw_path = urlsplit(self.path).path
            if raw_path == "/api/validate":
                self._handle_validate()
                return
            if raw_path == "/api/export":
                self._handle_export()
                return
            if raw_path == "/api/file":
                self._handle_file_post(state)
                return
            if raw_path == "/api/visual":
                self._handle_visual()
                return
            if raw_path == "/api/authoring":
                self._handle_authoring()
                return
            raise _HttpError(404, "未知路径")
        except _HttpError as exc:
            self._send_http_error(exc)
        except Exception as exc:
            self._send_internal_error(exc)

    # -- static -------------------------------------------------------------

    def _serve_static(self, name: str):
        content_type = STATIC_FILES.get(name)
        if content_type is None:
            raise _HttpError(404, "静态资源不存在")
        try:
            body = _asset_path(name).read_bytes()
        except (OSError, FileNotFoundError):
            raise _HttpError(404, "静态资源缺失")
        self._send_bytes(200, content_type, body)

    # -- API handlers -------------------------------------------------------

    def _handle_validate(self):
        data = self._read_json()
        if "text" not in data or not isinstance(data["text"], str):
            raise _HttpError(400, "text 字段必须是字符串")
        result = core.validate_definition(data["text"])
        if not result.get("ok") and not result.get("error"):
            errors_list = result.get("errors") or []
            result["error"] = (
                (errors_list[0].get("message") if errors_list else None)
                or "定义未通过同源校验")
        if not result.get("ok"):
            result.setdefault("code", result.get("stage") or "validation")
        self._send_json(200, result)

    def _handle_export(self):
        data = self._read_json()
        if "model" not in data:
            raise _HttpError(400, "缺少 model 字段")
        model = data["model"]
        try:
            text = core.serialize_definition(model)
        except errors.ValidationError as exc:
            message = str(exc)
            field = getattr(exc, "field", None) or core._extract_field(message)
            code = getattr(exc, "code", None) or core._classify_message(message)
            self._send_json(200, {
                "ok": False,
                "error": message,
                "code": code,
                "stage": code,
                "errors": [{"code": code, "message": message,
                            "field": field}],
                "text": None,
            })
            return
        result = dict(core.validate_definition(text))
        if result.get("ok"):
            normalized_in = core.normalize_model_for_compare(model)
            normalized_back = core.normalize_model_for_compare(
                result.get("model"))
            if normalized_in != normalized_back:
                result["ok"] = False
                result["stage"] = "shape"
                result["errors"] = list(result.get("errors") or []) + [{
                    "code": "shape",
                    "message": ("导出回读模型与输入模型的归一化语义不一致——"
                                "请检查模型是否含未知/缺失字段或值类型漂移"),
                    "field": None,
                }]
        if not result.get("ok") and not result.get("error"):
            errors_list = result.get("errors") or []
            result["error"] = (
                (errors_list[0].get("message") if errors_list else None)
                or "导出模型未通过同源校验")
        if not result.get("ok"):
            result.setdefault("code", result.get("stage") or "validation")
        result["text"] = text
        self._send_json(200, result)

    def _handle_visual(self):
        data = self._read_json()
        try:
            request = _materialize_visual_request(data)
            view = visual.build_view(request)
        except errors.ValidationError as exc:
            code = getattr(exc, "code", None) or "validation"
            self._send_json(400, {
                "ok": False,
                "error": str(exc),
                "code": code,
            })
            return
        except RecursionError:
            self._send_json(400, {
                "ok": False,
                "error": "visual 请求或输出嵌套过深，已拒绝",
                "code": "validation",
            })
            return
        self._send_json(200, {"ok": True, **view})

    def _handle_authoring(self):
        """纯 JSON 只读统一路由：不物化 model、不读写本地文件、不要求写回头。"""
        data = self._read_json()
        try:
            result = authoring.handle_request(data)
        except errors.ValidationError as exc:
            self._send_json(400, {
                "ok": False,
                "error": str(exc),
                "code": getattr(exc, "code", None) or "validation",
            })
            return
        except RecursionError:
            self._send_json(400, {
                "ok": False,
                "error": "authoring 请求或输出嵌套过深，已拒绝",
                "code": "validation",
            })
            return
        except MemoryError:
            self._send_json(400, {
                "ok": False,
                "error": "authoring 请求或输出过大，已拒绝",
                "code": "validation",
            })
            return
        self._send_json(200, result)

    def _handle_file_get(self, state: WorkbenchState):
        name = self._query_name()
        # 路径遍历/非法名先拒绝（任何模式均 400）
        if name is not None:
            try:
                name = _validate_name(name)
            except errors.ValidationError as exc:
                raise _HttpError(400, str(exc))
        if state.mode == "demo":
            raise _HttpError(
                403,
                "demo 模式仅提供离线演示，不读取本地文件；请用 --value 指定"
                "定义文件或工程目录后重开工作台",
                code="demo_mode")
        if name is None and state.mode == "file":
            name = state.root.name
        if name is None:
            raise _HttpError(400, "缺少 name 查询参数")
        try:
            payload = state.read_file(name)
        except errors.ValidationError as exc:
            raise _HttpError(400, str(exc))
        except PermissionError as exc:
            raise _HttpError(403, str(exc))
        except errors.NotFoundError as exc:
            raise _HttpError(404, str(exc))
        except OSError as exc:
            raise _HttpError(500, f"读取文件失败: {exc}")
        self._send_json(200, {"ok": True, **payload})

    @staticmethod
    def _conflict_snapshot(path: Path):
        try:
            if path.is_symlink() or not path.is_file():
                return None, None
            data = path.read_bytes()
        except OSError:
            return None, None
        return (hashlib.sha256(data).hexdigest(),
                data.decode("utf-8", errors="replace"))

    @classmethod
    def _write_conflict_payload(cls, path: Path, expected: str | None, exc):
        """事务层 baseline 不匹配 → 409 冲突载荷；其他写失败返回 None。

        expected=None 对应 create_new 分支（期望提交期目标仍不存在）。"""
        message = str(exc)
        lowered = message.lower()
        current_sha, server_text = cls._conflict_snapshot(path)
        changed = current_sha != expected
        markers = ("baseline", "已变化", "已取消写入", "changed", "conflict",
                   "冲突")
        looks_baseline = any(marker in lowered for marker in markers) \
            or any(marker in message for marker in ("已变化", "已取消写入", "冲突"))
        if not changed and not looks_baseline:
            return None
        return {"server_sha256": current_sha, "server_text": server_text}

    def _handle_file_post(self, state: WorkbenchState):
        if state.mode == "demo":
            raise _HttpError(
                403,
                "demo 模式禁止写盘（仅离线演示）；请用 --value 打开文件或工程目录",
                code="demo_mode")
        name = self._query_name()
        try:
            if name is None and state.mode == "file":
                name = state.root.name
            if name is None:
                raise errors.ValidationError("缺少 name 查询参数")
            name = _validate_name(name)
        except errors.ValidationError as exc:
            raise _HttpError(400, str(exc))
        if self.headers.get(WORKBENCH_HEADER) != "1":
            raise _HttpError(
                403,
                f"写回需要请求头 {WORKBENCH_HEADER}: 1（防跨站误触）")
        data = self._read_json()
        text = data.get("text")
        if not isinstance(text, str):
            raise _HttpError(400, "text 字段必须是字符串")
        validation = core.validate_definition(text)
        if not validation.get("ok"):
            errors_list = validation.get("errors") or []
            first = errors_list[0] if errors_list else {}
            message = first.get("message") or "定义未通过同源校验"
            code = first.get("code") or validation.get("stage") or "validation"
            self._send_json(400, {
                "ok": False,
                "error": message,
                "code": code,
                "stage": validation.get("stage"),
                "errors": errors_list,
            })
            return
        if validation.get("read_only") or validation.get("version") == "v1":
            self._send_json(403, {
                "ok": False,
                "error": "read_only：v1 定义只读，工作台不写回 v1 文件"
                         "（仅可读与迁移预览）",
                "code": "read_only",
            })
            return
        try:
            name, path = state.write_target(name)
        except errors.ValidationError as exc:
            raise _HttpError(400, str(exc))
        except PermissionError as exc:
            raise _HttpError(403, str(exc))
        except errors.NotFoundError as exc:
            raise _HttpError(404, str(exc))
        current_bytes = None
        if path.exists():
            try:
                current_bytes = path.read_bytes()
            except OSError as exc:
                raise _HttpError(500, f"读取现有文件失败: {exc}")
        current_sha = (hashlib.sha256(current_bytes).hexdigest()
                       if current_bytes is not None else None)
        content = text.encode("utf-8")
        if current_sha is None:
            # 新文件创建必须显式声明 create_new；存在目标时该标志无意义（忽略）
            if data.get("create_new") is not True:
                self._send_json(400, {
                    "ok": False,
                    "error": "目标文件不存在；创建新文件需显式传入 "
                             "create_new: true",
                    "code": "create_new_required",
                })
                return
            try:
                transactions.write_many(
                    {path: content}, baselines={path: None})
            except Exception as exc:
                conflict = self._write_conflict_payload(path, None, exc)
                if conflict is None and (path.is_symlink() or path.exists()):
                    current_sha, server_text = self._conflict_snapshot(path)
                    conflict = {
                        "server_sha256": current_sha,
                        "server_text": server_text,
                    }
                if conflict is not None:
                    self._send_json(409, {
                        "ok": False,
                        "conflict": True,
                        "error": "新建冲突：目标文件在事务提交前已被创建，"
                                 "已取消写入",
                        "code": "create_conflict",
                        **conflict,
                    })
                    return
                self._send_json(500, {
                    "ok": False,
                    "error": f"写回失败（当前工作未受影响，可重试）: {exc}",
                    "code": "internal",
                })
                return
        else:
            expected = data.get("expected_sha256")
            if expected is None or (isinstance(expected, str)
                                    and not expected.strip()):
                self._send_json(409, {
                    "ok": False,
                    "error": "目标文件已存在；写回必须提供 expected_sha256"
                             "（当前磁盘基线 sha256）",
                    "code": "expected_sha256_required",
                })
                return
            if not isinstance(expected, str):
                raise _HttpError(400, "expected_sha256 必须是非空字符串")
            if expected != current_sha:
                server_text = (current_bytes.decode("utf-8", errors="replace")
                               if current_bytes is not None else None)
                self._send_json(409, {
                    "ok": False,
                    "conflict": True,
                    "error": "写回冲突：磁盘文件已被外部修改（sha256 不匹配）",
                    "code": "conflict",
                    "server_sha256": current_sha,
                    "server_text": server_text,
                })
                return
            try:
                transactions.write_many(
                    {path: content}, baselines={path: expected})
            except Exception as exc:
                conflict = self._write_conflict_payload(path, expected, exc)
                if conflict is not None:
                    self._send_json(409, {
                        "ok": False,
                        "conflict": True,
                        "error": "写回冲突：文件在事务提交前已被修改，已取消写入",
                        "code": "conflict",
                        **conflict,
                    })
                    return
                self._send_json(500, {
                    "ok": False,
                    "error": f"写回失败（当前工作未受影响，可重试）: {exc}",
                    "code": "internal",
                })
                return
        digest = hashlib.sha256(content).hexdigest()
        state.active = name
        self._send_json(200, {
            "ok": True,
            "name": name,
            "sha256": digest,
            "bytes": len(content),
        })


def create_server(state: WorkbenchState | None = None, port: int = 0):
    """创建仅绑定 127.0.0.1 的本地工作台服务器。"""
    if state is None:
        state = WorkbenchState(None)
    if port is None:
        port = 0
    server = ThreadingHTTPServer(("127.0.0.1", port), WorkbenchHandler)
    server.workbench_state = state
    server.daemon_threads = True
    return server


def cmd_workbench(project_path=None, port=None) -> int:
    """CLI 入口：启动本地工作台，Ctrl+C 关闭。"""
    if port is None:
        port = DEFAULT_PORT
    if isinstance(port, bool) or not isinstance(port, int) \
            or not (0 <= port <= 65535):
        raise errors.ValidationError(
            f"--port 必须是 0-65535 的整数（收到 {port!r}）")
    state = WorkbenchState(Path(project_path).expanduser()
                           if project_path else None)
    server = create_server(state, port=port)
    host, bound_port = server.server_address[:2]
    url = f"http://127.0.0.1:{bound_port}/"
    if state.mode == "demo":
        mode_line = ("demo（离线演示：仅提供合成演示模型与资源目录，"
                     "不读写本地文件、不写盘）")
    elif state.mode == "file":
        mode_line = f"file（读写单个定义文件：{state.target}）"
    else:
        mode_line = (f"project（工程目录根层文件：{state.target}；"
                     "只允许单层普通文件名）")
    print("Deterline 本地作者工作台")
    print(f"  地址: {url}（仅绑定 {host} / localhost，本机回环）")
    print(f"  模式: {mode_line}")
    print("  说明: 不调用 UTMT、不启动游戏；导出 YAML 与 CLI 命令文本需前台执行；"
          "写回经事务层（备份/journal）。")
    print("  关闭: 在此终端按 Ctrl+C。")
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n收到 Ctrl+C，正在关闭工作台…")
    finally:
        server.server_close()
        print("工作台已关闭。")
        sys.stdout.flush()
    return 0
