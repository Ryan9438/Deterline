# D04.40 创作流转可执行验收清单（含 D04.39 作者流程 walkthrough）

> **证据边界与待验声明（如实）**：本清单中的命令行代码块均可直接复制执行，用于复核核心路由、CLI、`/api/authoring` 与本目录 16 个成功样例 + 5 个失败样例；2026-12-19 已用真实 Chrome（Google Chrome 159.0.8154.107，Playwright 1.60 驱动，headless；ZCode IAB 可见窗口抽样）完成 `tab-authoring` 自动化 E2E：**342 项检查全部通过**（16 成功样例经文件输入逐一与 API 响应比对、5 失败样例客户端/HTTP 400、导出/复制/剪贴板、偏好恢复、2MB 上限、键盘执行、375/640/768/1280 无横向溢出），详见外层 `AUDIT_2026-11-07/24-工作台真实浏览器E2E复验-2026-12-19.md`。**人工/辅助技术前台复验仍为待验卡**，工作台 UI 人工步骤按实际控件复验并记录偏差。
>
> **安全约束**：全流程只使用仓库内 `samples/authoring/` 的**原创合成**请求（纯 JSON + 本地生成的 1×1/2×2 PNG 占位 base64）、`mktemp -d /tmp/...` 创建的临时工作区，以及本机回环 `127.0.0.1` 工作台。**不碰真实存档、Steam 目录、`game.ios`、UTMT 工具链/工作区**；不启动游戏；不写仓库样例文件；不 commit/push。工作台 `/api/authoring` 是只读端点，不写盘/不写回工程。测试/临时文件只用 `tempfile` 与 `Path.write_text`（或本清单的 `mktemp` 目录），收尾时清理。

所有命令都在仓库根目录执行：

```bash
cd "<repo-root>"   # 替换为实际检出的仓库根目录（如 /path/to/Deterline）；不读取本目录外的游戏/存档文件
```

## 0. 环境与契约自检（不写盘）

- [ ] 检查 Python 与模块自描述（50 op / 三模块计数）：

  ```bash
  python3 --version
  PYTHONPATH=scripts python3 - <<'PY'
  from deterline import authoring
  desc = authoring.describe()
  assert desc["schema"] == "deterline.author-request/v1"
  assert desc["modules"] == ["project", "localization", "assets"]
  assert desc["counts"] == {"project": 16, "localization": 17, "assets": 17}
  assert desc["total_ops"] == 50
  print("describe ok:", desc["counts"], "total_ops =", desc["total_ops"])
  PY
  ```

- [ ] 确认样例目录文件完整（应输出 16 个请求、5 个失败请求、README/checklist 共 23 个文件）：

  ```bash
  ls samples/authoring/requests/*.json | wc -l      # 期望 16
  ls samples/authoring/requests_invalid/*.json | wc -l  # 期望 5
  find samples/authoring -type f | wc -l             # 期望 23
  ```

- [ ] 准备临时工作区（只写 `/tmp` 下的临时目录；后续命令共用同一个 shell 会话或重新设置 `WORK`）：

  ```bash
  set -e
  WORK="$(mktemp -d /tmp/deterline-d04-verify.XXXXXX)"
  echo "WORK=$WORK"
  ```

## 1. 三模块代表请求 CLI `--json` 验证

- [ ] **project/merge**：多文件工程合并（期望 `ok:true`、`summary.rooms==3`、`defn_sha256` 以 `b93bcf83` 开头）：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/project_merge.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["module"]=="project" and d["op"]=="merge"; assert d["summary"]=={"chapters":2,"rooms":3,"npcs":2,"doors":1,"states":2,"order":3,"text_languages":1,"actions":0}; assert d["defn_sha256"].startswith("b93bcf83"); print("project/merge ok")'
  ```

- [ ] **project/diff_projects**（待审变更包）：期望 `change_package.schema=="deterline.author-change-package/v1"`、`package_sha256` 以 `2e95a667` 开头、5 条 operations：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/project_diff_package.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); p=d["change_package"]; assert d["ok"] is True and p["schema"]=="deterline.author-change-package/v1" and p["package_sha256"].startswith("2e95a667") and len(p["operations"])==5; assert {o["op"] for o in p["operations"]}=={"chapter.rename","chapter.modify","node.modify","text.change"}; print("project/diff_projects + change_package ok")'
  ```

- [ ] **project/build_from_three_inputs** 与 **project/roundtrip_definition**（三输入统一计划/往返）：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/project_three_inputs.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["primary_lang"]=="zh" and d["languages"]==["en","zh"]; assert sorted(d["project_files"])==["chapters/main.yaml","project.json","texts/en.json","texts/zh.json"]; assert d["consistency"]["ok"] is True and d["consistency"]["warnings"][0]["code"]=="order_auto_generated"; print("project/build_from_three_inputs ok")'
  python3 run.py --action authoring --value samples/authoring/requests/project_roundtrip.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["equivalent"] is True and d["differences"]==[] and d["defn_sha256"]==d["roundtrip_defn_sha256"]; print("project/roundtrip_definition ok")'
  ```

- [ ] **localization/export_table**（稳定 ID 文本表）：期望 4 条稳定 ID、`source_sha256` 以 `b0c668e3` 开头、`marker_count==6`：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/localization_export_table.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["schema"]=="deterline.text-table/v1" and [e["id"] for e in d["entries"]]==["npc:painter:prompt","npc:painter:yes_text","npc:painter:no_text","npc:lamplighter:prompt"] and d["summary"]["marker_count"]==6 and d["source_sha256"].startswith("b0c668e3"); print("localization/export_table ok")'
  ```

- [ ] **localization/import_table**（缺译/移动/弃用判定）与 **localization/merge_translation**：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/localization_import_merge.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["clean"] is False; assert [m["id"] for m in d["missing"]]==["npc:painter:yes_text"] and d["missing"][0]["reason"]=="empty_text"; assert [m["id"] for m in d["moved"]]==["npc:painter:no_text"] and d["moved"][0]["old_context"]["order_index"]==9 and d["moved"][0]["new_context"]["order_index"]==0; assert [x["id"] for x in d["deprecated"]]==["npc:ghost:prompt"]; print("localization/import_table ok")'
  python3 run.py --action authoring --value samples/authoring/requests/localization_merge_translation.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["clean"] is True and d["summary"]["updated"]==1 and d["summary"]["unchanged"]==3; print("localization/merge_translation ok")'
  ```

- [ ] **localization/layout_check**（B03 行宽/布局）与 **marker_check**（控制标记）：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/localization_layout_marker.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); n=d["nodes"][0]; assert d["ok"] is True and d["summary"]["overflow_lines"]==1 and n["raw_preserved"] is True and n["wrap"]["applied"] is True and n["wrap"]["mode"]=="b03-wrap" and n["wrap"]["overflow_lines"]==0 and n["suggestion"]["overflow_lines_after"]==0; print("localization/layout_check ok")'
  python3 run.py --action authoring --value samples/authoring/requests/localization_marker_check.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); n=d["nodes"][0]; assert d["ok"] is True and n["equal"] is False and n["missing"][0]["sequence"]=="&" and n["missing"][0]["offset"]==4 and n["missing"][0]["target_offset"] is None; print("localization/marker_check ok")'
  ```

- [ ] **localization/roundtrip** 与 **fallback_preview**：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/localization_roundtrip.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["equivalent"] is True and d["marker_ok"] is True and d["changed_ids"]==["npc:lamplighter:prompt","npc:painter:no_text","npc:painter:prompt","npc:painter:yes_text"]; assert d["roundtrip_sha256"].startswith("d8b460e1") and d["source_sha256"].startswith("f58e7930"); print("localization/roundtrip ok")'
  python3 run.py --action authoring --value samples/authoring/requests/localization_fallback_preview.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["summary"]=={"total":4,"target":1,"fallback":0,"source":3,"override":0}; print("localization/fallback_preview ok")'
  ```

- [ ] **assets/catalog_validate**（原创目录 + 1×1 合法 PNG base64）与 **png_check**：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/assets_catalog_png.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["count"]==2 and [a["id"] for a in d["assets"]]==["bg_sample_hall","spr_sample_hero"]; assert d["digest"]=="42aa67f995a9d1d66b5cc8e52e9b01ec3dcb61845fb3d0e7a5caf3f3a1f70968"; assert d["assets"][1]["data_base64"].startswith("iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB"); print("assets/catalog_validate ok")'
  python3 run.py --action authoring --value samples/authoring/requests/assets_png_check.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); it=d["items"][0]; assert d["ok"] is True and d["valid"] is True and (it["width"],it["height"],it["bit_depth"],it["color_type"],it["has_alpha"])==(1,1,8,6,True); print("assets/png_check ok")'
  ```

- [ ] **assets/export_used**（按章节导出 + 依赖树 + 哈希对账）：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/assets_export_used.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["shared"]==["spr_sample_hero"] and d["included_assets"]==["bg_sample_hall","spr_sample_hero"] and d["excluded_assets"]==["spr_sample_rare","spr_sample_side"] and d["missing"]==[] and d["reconciliation_ok"] is True and d["package_matches_dependency_tree"] is True and d["summary"]["tree_nodes"]==3; print("assets/export_used ok")'
  ```

- [ ] **assets/change_package** 与 **assets/rebuild_package**：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/assets_change_package.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["valid"] is True and d["summary"]=={"added":1,"deleted":1,"replaced":1,"renamed":1,"unchanged":0,"files_added":1,"files_removed":1,"files_changed":1,"refs_added":0,"refs_removed":0,"refs_updated":1}; assert d["package_sha256"]=="843b0b4b252e1d921a1d1342ba081e5d878c82add491b00d1c0c8b1f681e65db"; print("assets/change_package ok")'
  python3 run.py --action authoring --value samples/authoring/requests/assets_rebuild_package.json --json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["rebuilt"] is True and d["fail_closed"] is False and d["hashes_ok"] is True and d["dimensions_ok"] is True and d["diagnostics"]==[] and [r["status"] for r in d["reconciliation"]]==["ok","ok"]; print("assets/rebuild_package ok")'
  ```

- [ ] **全部 16 个成功样例逐一验证**（`--json`，断言 `ok:true` 且 schema 合法），并把结果写到临时工作区 `$WORK` 供后续检查：

  ```bash
  for f in samples/authoring/requests/*.json; do
    name="$(basename "$f" .json)"
    python3 run.py --action authoring --value "$f" --json > "$WORK/$name.out.json"
    python3 - "$WORK/$name.out.json" <<'PY'
  import json, sys
  d = json.load(open(sys.argv[1], encoding="utf-8"))
  assert d.get("ok") is True, (sys.argv[1], d.get("ok"), d.get("error"))
  assert isinstance(d.get("schema"), str) and d["schema"].startswith("deterline."), d.get("schema")
  print("ok:", d.get("module"), "/", d.get("op"), "->", d["schema"])
  PY
  done
  echo "16 个成功样例全部通过"
  ```

- [ ] **人读摘要**（不带 `--json`，rc=0 且输出中文摘要标题）：

  ```bash
  python3 run.py --action authoring --value samples/authoring/requests/localization_layout_marker.json
  # 期望首行含：--- authoring localization/layout_check（schema: deterline.layout-check/v1） ---
  ```

- [ ] **确定性与无本机路径泄漏**（两次运行 canonical 字节级一致；全部输出不含 `/Users/`、`/home/`、`C:\`、`Desktop`、`file://`）：

  ```bash
  for name in project_merge localization_import_merge assets_export_used; do
    python3 run.py --action authoring --value "samples/authoring/requests/$name.json" --json > "$WORK/$name.a.json"
    python3 run.py --action authoring --value "samples/authoring/requests/$name.json" --json > "$WORK/$name.b.json"
    cmp -s "$WORK/$name.a.json" "$WORK/$name.b.json" || { echo "NON-DETERMINISTIC $name"; exit 1; }
  done
  python3 - "$WORK" <<'PY'
  import pathlib, sys
  bad = ("/Users/", "/home/", "C:\\", "\\\\Users\\\\", "Desktop", "file://", "/Applications/Steam")
  for p in pathlib.Path(sys.argv[1]).glob("*.out.json"):
      text = p.read_text(encoding="utf-8")
      for marker in bad:
          assert marker not in text, (p.name, marker)
  print("确定性 & 无本机路径泄漏 ok")
  PY
  ```

- [ ] 可选直接经工作台 `/api/authoring` 复核（需先按 §2 启动工作台）：

  ```bash
  curl -sS -X POST http://127.0.0.1:8765/api/authoring \
    -H 'Content-Type: application/json' \
    --data-binary @samples/authoring/requests/assets_catalog_png.json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["digest"]=="42aa67f995a9d1d66b5cc8e52e9b01ec3dcb61845fb3d0e7a5caf3f3a1f70968"; print("POST /api/authoring ok")'
  ```

### 失败用例（未知 schema/op、非法 JSON/NaN、不安全路径等）

- [ ] **全部 5 个失败请求**经 CLI `--json` 均应 rc=1、输出 `deterline.author-error/v1` 错误信封、`ok:false`、`error` 为中文可读消息，且无本机路径泄漏：

  ```bash
  set +e
  for f in samples/authoring/requests_invalid/*.json; do
    name="$(basename "$f")"
    out="$(python3 run.py --action authoring --value "$f" --json 2>&1)"
    rc=$?
    if [ "$rc" -eq 0 ]; then echo "UNEXPECTED OK: $name"; set -e; exit 1; fi
    printf '%s' "$out" | python3 -c 'import json, re, sys; name=sys.argv[1]; d=json.load(sys.stdin); assert d["ok"] is False, d; assert d["schema"]=="deterline.author-error/v1", d; assert d.get("error") and re.search(r"[\u4e00-\u9fff]", d["error"]), d; assert "/Users/" not in json.dumps(d, ensure_ascii=False), d; print("rejected:", name, "code=", d.get("code"), "error=", d["error"][:48])' "$name"
  done
  set -e
  echo "5 个失败请求均被 CLI 拒绝"
  ```

  预期摘要：`invalid_schema.json` → `code=validation`（`authoring.schema 必须是 deterline.author-request/v1`）；`invalid_op.json` → `code=validation`（`不支持 'no_such_op'`）；`invalid_module.json` → `code=validation`（`module 必须是 project/localization/assets`）；`invalid_nan.json` → CLI 严格 JSON 解析拒绝（`code=invalid_json`，`非有限`）；`unsafe_project_path.json` → `code=validation`（路径分隔符/穿越拒绝）。

- [ ] **非法 JSON 语法**（临时损坏文件，只写 `$WORK`）：

  ```bash
  BAD="$WORK/broken.json"
  printf '{"schema": "deterline.author-request/v1", "module": "project", "op": "merge", ' > "$BAD"
  set +e
  python3 run.py --action authoring --value "$BAD" --json > "$WORK/broken.out.json"
  rc=$?
  set -e
  [ "$rc" -eq 1 ] || { echo "非法 JSON 未拒绝"; exit 1; }
  python3 - "$WORK/broken.out.json" <<'PY'
  import json, sys
  d = json.load(open(sys.argv[1], encoding="utf-8"))
  assert d["ok"] is False and d["schema"] == "deterline.author-error/v1" and d["code"] == "invalid_json", d
  assert "不是合法 JSON" in d["error"], d
  print("非法 JSON 拒绝 ok:", d["code"])
  PY
  ```

- [ ] **NaN 核心路由守卫**（Python `json.loads` 默认接受 `NaN`，因此可直接复验模块的非有限值守卫；CLI 侧会先在严格 JSON 解析层拒绝）：

  ```bash
  PYTHONPATH=scripts python3 - <<'PY'
  import json
  from pathlib import Path
  from deterline import authoring, errors
  req = json.loads(Path("samples/authoring/requests_invalid/invalid_nan.json").read_text(encoding="utf-8"))
  try:
      authoring.handle_request(req)
  except errors.ValidationError as exc:
      assert "非有限" in str(exc), str(exc)
      print("核心路由 NaN 拒绝 ok:", str(exc))
  else:
      raise AssertionError("NaN 未拒绝")
  PY
  ```

- [ ] **未知 schema / 未知模块 / 跨模块 op / 不安全路径**核心路由中文错误：

  ```bash
  PYTHONPATH=scripts python3 - <<'PY'
  import json
  from pathlib import Path
  from deterline import authoring, errors
  cases = {
      "invalid_schema.json": "schema",
      "invalid_op.json": "不支持",
      "invalid_module.json": "module",
      "unsafe_project_path.json": "路径",
  }
  for name, token in cases.items():
      req = json.loads((Path("samples/authoring/requests_invalid") / name).read_text(encoding="utf-8"))
      try:
          authoring.handle_request(req)
      except errors.ValidationError as exc:
          msg = str(exc)
          assert token in msg and "/Users/" not in msg, (name, msg)
          print(name, "->", msg[:64])
      else:
          raise AssertionError(f"{name} 未抛 ValidationError")
  try:
      authoring.handle_request({"schema": "deterline.author-request/v1", "module": "project", "op": "export_table"})
  except errors.ValidationError as exc:
      assert "不支持" in str(exc)
      print("cross-module op ->", str(exc)[:64])
  else:
      raise AssertionError("跨模块 op 未拒绝")
  PY
  ```

- [ ] **不合法顶层字段/路径穿越**（补充）：向 `localization/export_table` 传 `files={"../escape.yaml": defn}` 已在 `unsafe_project_path.json` 覆盖；此处用临时请求确认带未知顶层键也被拒绝（localization 严格白名单）：

  ```bash
  python3 - "$WORK" <<'PY'
  import json, pathlib, sys
  w = pathlib.Path(sys.argv[1])
  req = json.loads((pathlib.Path("samples/authoring/requests/localization_export_table.json")).read_text(encoding="utf-8"))
  req["bogus_key"] = 1
  (w / "unknown_key.json").write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
  PY
  set +e
  python3 run.py --action authoring --value "$WORK/unknown_key.json" --json > "$WORK/unknown_key.out.json"
  rc=$?
  set -e
  [ "$rc" -eq 1 ] || { echo "未知顶层字段未拒绝"; exit 1; }
  python3 - "$WORK/unknown_key.out.json" <<'PY'
  import json, sys
  d = json.load(open(sys.argv[1], encoding="utf-8"))
  assert d["ok"] is False and "未知顶层字段" in d["error"], d
  print("未知顶层字段拒绝 ok")
  PY
  ```

> 说明：`invalid_nan.json` 不是合法标准 JSON（含 `NaN` 常量），因此某些严格 JSON 工具会把它判为语法错误；本目录按“Python `json.loads` 可解析但核心模块必须拒绝非有限值”的方式提供核心守卫样例，CLI 严格解析也会拒绝（见上）。

## 2. 工作台 `/api/authoring` 与 `tab-authoring`（自动化真实浏览器 E2E 已跑；人工/AT 待验卡）

> **真实浏览器自动化 E2E 已复验（2026-12-19），人工/辅助技术前台复验仍为待验卡**：以下 curl 步骤可在本机回环执行；自动化 E2E 已覆盖 `tab-authoring` 的 342 项检查（详见外层 24），但人工逐项/辅助技术/视觉细判尚未验收，不把自动化结果等同人工签收。

- [ ] 在另一个终端启动工作台（仅绑定 `127.0.0.1`）：

  ```bash
  python3 run.py --action workbench
  # 另开终端/记录输出地址 http://127.0.0.1:8765/（端口占用时可加 --port）
  ```

- [ ] 检查 `/api/meta` 的 authoring 元数据（期望 `total_ops==50`、三模块计数 16/17/17、`endpoint:"/api/authoring"`）：

  ```bash
  curl -sS http://127.0.0.1:8765/api/meta \
    | python3 -c 'import json,sys; m=json.load(sys.stdin)["authoring"]; assert m["total_ops"]==50 and m["counts"]=={"project":16,"localization":17,"assets":17} and m["endpoint"]=="/api/authoring" and m["schema"]=="deterline.author-request/v1"; print("GET /api/meta authoring ok")'
  ```

- [ ] 成功 POST（只读端点，不要求写回 token；期望 200 且 `ok:true`）：

  ```bash
  curl -sS -X POST http://127.0.0.1:8765/api/authoring \
    -H 'Content-Type: application/json' \
    --data-binary @samples/authoring/requests/project_merge.json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] is True and d["patch_id"]=="det_authoring_sample" and d["summary"]["rooms"]==3; print("POST /api/authoring 200 ok")'
  ```

- [ ] 失败 POST（未知 op；期望 HTTP 400，JSON `{"ok":false,"error":"中文...","code":...}`）：

  ```bash
  set +e
  code="$(curl -sS -o "$WORK/http_invalid.json" -w '%{http_code}' -X POST http://127.0.0.1:8765/api/authoring \
    -H 'Content-Type: application/json' \
    --data-binary @samples/authoring/requests_invalid/invalid_op.json)"
  set -e
  [ "$code" = "400" ] || { echo "HTTP 期望 400，实际 $code"; exit 1; }
  python3 - "$WORK/http_invalid.json" <<'PY'
  import json, re, sys
  d = json.load(open(sys.argv[1], encoding="utf-8"))
  assert d["ok"] is False and "error" in d and re.search(r"[\u4e00-\u9fff]", d["error"]) and "不支持" in d["error"], d
  print("POST /api/authoring 400 中文错误 ok: code=", d.get("code"))
  PY
  ```

- [ ] 非法 JSON body / GET / 非 POST 方法边界（可选）：GET `/api/authoring` 期望 404；PUT/DELETE 期望 405；非法 JSON body 期望 400 中文错误（不 500；不泄露堆栈）。`/api/authoring` 不写盘、不改工程状态；重复 POST 与单次结果一致。

- [ ] **前台浏览器待验（自动化已跑，人工/AT 保留）**：打开 `http://127.0.0.1:8765/` → 切到 `tab-authoring` → 载入/粘贴 `samples/authoring/requests/` 下三模块代表请求与失败请求 → 核对页面显示与 CLI `--json` 结果一致、错误为中文可定位提示、页面不触发写盘或真实存档访问；检查网络请求仅本机回环资源。自动化结果见 §6 与外层 24（342 项检查通过，含 16 成功/5 失败/导出/复制/2MB/键盘/响应式）；人工/AT 复验结果填入 §6 签收表。验证结束后在启动终端 Ctrl-C 关闭工作台。

## 3. 自动化证据（只读测试）

- [ ] 运行本包测试与包纪律警戒线（必须全绿）：

  ```bash
  PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_authoring_samples tests.test_o2_step1 -v
  ```

  期望：`tests/test_authoring_samples.py` 覆盖 16 成功样例（确定性/无泄漏/逐项数字/失败样例中文错误/CLI 冒烟/HTTP 冒烟/文档一致性），`o2_step1` 全部通过，退出码 0。

- [ ] 配套模块/传输层测试（按环境运行）：

  ```bash
  PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_authoring tests.test_authoring_http tests.test_project tests.test_assets -v
  PYTHONPATH=scripts /opt/homebrew/bin/python3 -m unittest tests.test_localization -v
  ```

  **复测说明**：本批收口复测时 `tests.test_localization` 49 项全部通过（project 34 / assets 42 / authoring CLI 22 / HTTP 11 / samples 18 / UI 静态 23；D04 合计 199 Python 测试，另 Node 14）。如后续模块改动再次引入红灯，请如实记录并反馈修复，不要修改真实数据来凑绿。

## 4. D04.39 作者上新 / 翻译 / 恢复流程 walkthrough（新工作区）

> 目的：在一个全新临时工作区走通“读入 → 审查 → 构建 → 预览 → 恢复/撤销 → 清理”。**只写 `$WALK`（临时目录）与 `$WALK/out`**，不写仓库、不碰真实存档/Steam/`game.ios`/UTMT；流程中的“恢复/撤销”通过 JSON 重跑与反向变更包验证，不执行真实磁盘回滚。

- [ ] **准备新工作区**（把原创样例复制进临时区；仓库样例只读）：

  ```bash
  set -e
  WALK="$(mktemp -d /tmp/deterline-d04-walkthrough.XXXXXX)"
  mkdir -p "$WALK/requests" "$WALK/out"
  cp samples/authoring/requests/*.json "$WALK/requests/"
  echo "WALK=$WALK"
  ```

### 步骤 1：读入（上新工程与文本表）

- [ ] 合并多文件工程、导出稳定 ID 文本表，并核对原值与计数：

  ```bash
  python3 run.py --action authoring --value "$WALK/requests/project_merge.json" --json > "$WALK/out/merge.json"
  python3 run.py --action authoring --value "$WALK/requests/localization_export_table.json" --json > "$WALK/out/export.json"
  python3 - "$WALK/out/merge.json" "$WALK/out/export.json" <<'PY'
  import json, sys
  merge = json.load(open(sys.argv[1], encoding="utf-8"))
  export = json.load(open(sys.argv[2], encoding="utf-8"))
  assert merge["ok"] is True and merge["summary"]["rooms"] == 3 and merge["defn_sha256"].startswith("b93bcf83")
  assert export["ok"] is True and len(export["entries"]) == 4 and export["source_sha256"].startswith("b0c668e3")
  print("读入 ok: rooms=3, text entries=4")
  PY
  ```

### 步骤 2：审查（待审变更包、缺译/移动/弃用）

- [ ] 生成工程差异与待审变更包，检查待译导入报告：

  ```bash
  python3 run.py --action authoring --value "$WALK/requests/project_diff_package.json" --json > "$WALK/out/diff.json"
  python3 run.py --action authoring --value "$WALK/requests/localization_import_merge.json" --json > "$WALK/out/import.json"
  python3 - "$WALK/out/diff.json" "$WALK/out/import.json" <<'PY'
  import json, sys
  diff = json.load(open(sys.argv[1], encoding="utf-8"))
  imp = json.load(open(sys.argv[2], encoding="utf-8"))
  pkg = diff["change_package"]
  assert diff["ok"] is True and pkg["schema"] == "deterline.author-change-package/v1"
  assert pkg["package_sha256"].startswith("2e95a667")
  assert {o["op"] for o in pkg["operations"]} == {"chapter.rename","chapter.modify","node.modify","text.change"}
  assert imp["ok"] is True and imp["clean"] is False
  assert [m["id"] for m in imp["missing"]] == ["npc:painter:yes_text"]
  assert [m["id"] for m in imp["moved"]] == ["npc:painter:no_text"]
  assert [d["id"] for d in imp["deprecated"]] == ["npc:ghost:prompt"]
  print("审查 ok: change_package ops=%d, missing/moved/deprecated=1/1/1" % len(pkg["operations"]))
  PY
  ```

### 步骤 3：构建（三输入统一工程、文本往返、素材变更包）

- [ ] 三输入构建 + 文本往返 + 素材变更包：

  ```bash
  python3 run.py --action authoring --value "$WALK/requests/project_three_inputs.json" --json > "$WALK/out/three.json"
  python3 run.py --action authoring --value "$WALK/requests/localization_roundtrip.json" --json > "$WALK/out/roundtrip.json"
  python3 run.py --action authoring --value "$WALK/requests/assets_change_package.json" --json > "$WALK/out/change.json"
  python3 - "$WALK/out/three.json" "$WALK/out/roundtrip.json" "$WALK/out/change.json" <<'PY'
  import json, sys
  three, rt, ch = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:4])
  assert three["ok"] is True and three["primary_lang"] == "zh" and sorted(three["project_files"]) == ["chapters/main.yaml","project.json","texts/en.json","texts/zh.json"]
  assert rt["ok"] is True and rt["equivalent"] is True and rt["marker_ok"] is True and rt["roundtrip_sha256"].startswith("d8b460e1")
  assert ch["ok"] is True and ch["valid"] is True and ch["summary"]["added"] == 1 and ch["summary"]["renamed"] == 1 and ch["package_sha256"].startswith("843b0b4b")
  print("构建 ok: three-inputs/roundtrip/assets change package")
  PY
  ```

### 步骤 4：预览（布局/标记/回退/PNG/依赖树）

- [ ] 预览检查与导出依赖树对账：

  ```bash
  python3 run.py --action authoring --value "$WALK/requests/localization_layout_marker.json" --json > "$WALK/out/layout.json"
  python3 run.py --action authoring --value "$WALK/requests/localization_marker_check.json" --json > "$WALK/out/marker.json"
  python3 run.py --action authoring --value "$WALK/requests/localization_fallback_preview.json" --json > "$WALK/out/fallback.json"
  python3 run.py --action authoring --value "$WALK/requests/assets_png_check.json" --json > "$WALK/out/png.json"
  python3 run.py --action authoring --value "$WALK/requests/assets_export_used.json" --json > "$WALK/out/export_used.json"
  python3 - "$WALK/out" <<'PY'
  import json, pathlib, sys
  out = pathlib.Path(sys.argv[1])
  layout = json.loads((out / "layout.json").read_text(encoding="utf-8"))
  marker = json.loads((out / "marker.json").read_text(encoding="utf-8"))
  fb = json.loads((out / "fallback.json").read_text(encoding="utf-8"))
  png = json.loads((out / "png.json").read_text(encoding="utf-8"))
  ex = json.loads((out / "export_used.json").read_text(encoding="utf-8"))
  assert layout["nodes"][0]["raw_preserved"] is True and layout["nodes"][0]["wrap"]["overflow_lines"] == 0
  assert marker["nodes"][0]["missing"][0]["sequence"] == "&"
  assert fb["summary"] == {"total":4,"target":1,"fallback":0,"source":3,"override":0}
  assert png["valid"] is True and png["items"][0]["has_alpha"] is True
  assert ex["reconciliation_ok"] is True and ex["package_matches_dependency_tree"] is True and ex["shared"] == ["spr_sample_hero"]
  print("预览 ok: layout/marker/fallback/png/export_used")
  PY
  ```

- [ ] **工作台页面预览（自动化已覆盖，人工/AT 可选）**：在 §2 的 `http://127.0.0.1:8765/` `tab-authoring` 中逐个载入上述请求，确认页面预览数值与 `$WALK/out/*.json` 一致、错误态可读、无写盘。2026-12-19 真实 Chrome 自动化 E2E 已逐一比对 16 成功样例的页面结果 JSON 与服务端响应一致（外层 24）；人工/AT 复验仍为待验卡。

### 步骤 5：恢复 / 撤销（JSON 级校验）

- [ ] **素材反向变更包**（交换 old/new，生成 rollout 请求只写 `$WALK`；验证可回滚到 v1）与 **工程/文本一致性重跑**（原输入未改，恢复后应回到原 sha）：

  ```bash
  python3 - "$WALK" <<'PY'
  import json, pathlib, sys
  walk = pathlib.Path(sys.argv[1])
  req = json.loads((walk / "requests/assets_change_package.json").read_text(encoding="utf-8"))
  req["old"], req["new"] = req["new"], req["old"]
  (walk / "requests/rollback_assets.json").write_text(json.dumps(req, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
  print("已生成临时反向请求:", walk / "requests/rollback_assets.json")
  PY
  python3 run.py --action authoring --value "$WALK/requests/rollback_assets.json" --json > "$WALK/out/rollback.json"
  python3 run.py --action authoring --value "$WALK/requests/project_roundtrip.json" --json > "$WALK/out/restore_roundtrip.json"
  python3 - "$WALK/out/rollback.json" "$WALK/out/restore_roundtrip.json" "$WALK/out/merge.json" <<'PY'
  import json, sys
  rollback, rt, merge = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:4])
  assert rollback["ok"] is True and rollback["valid"] is True
  assert rollback["summary"] == {"added":1,"deleted":1,"replaced":1,"renamed":1,"unchanged":0,"files_added":1,"files_removed":1,"files_changed":1,"refs_added":0,"refs_removed":0,"refs_updated":1}
  assert rollback["renamed"][0]["old_id"] == "spr_b2" and rollback["renamed"][0]["new_id"] == "spr_b"
  assert rt["ok"] is True and rt["equivalent"] is True and rt["defn_sha256"] == merge["defn_sha256"]
  print("恢复/撤销校验 ok: 反向变更包有效，工程往返回到原 defn_sha256")
  PY
  ```

- [ ] 恢复说明（如实）：本 walkthrough 全程未写真实工作区，也不改仓库样例；因此“恢复”= 用原始输入重跑校验原 sha（已在上一步完成）+ 丢弃 `$WALK/out`。若在前台真实工程中执行写入，请使用原工作台/CLI 的备份与 undo 流程（由 D02/前台 CLI 负责），不要手工碰真实存档/Steam/`game.ios`；本包不提供真实磁盘恢复命令，也不声称已执行真实回滚。

### 步骤 6：收尾清理

- [ ] 确认工作台已关闭：在工作台终端 Ctrl-C；`lsof -iTCP:8765 -sTCP:LISTEN` 应无本进程监听（或仅显示你确认过的进程）。

- [ ] 清理临时工作区并确认仓库样例未被改动：

  ```bash
  rm -rf "$WALK"
  rm -rf "$WORK"
  ls -d /tmp/deterline-d04-walkthrough.* 2>/dev/null && echo "仍有残留，请检查" || echo "临时工作区已清理"
  find samples/authoring -type f | wc -l   # 期望仍为 23
  # 仓库样例只读：查看是否有意外改动（不要 commit/push）
  git status --short samples/authoring
  ```

- [ ] 确认未触碰真实文件：本清单未执行任何针对真实存档、Steam、`game.ios`、UTMT 的读写/启动命令；如终端历史中发现任何此类命令，立即停止并在记录中注明（本流程不授权访问它们）。

## 5. 失败/边界复核汇总表

| 用例 | 文件 | 期望 CLI 退出码 / 错误信封 | 期望核心路由 |
| --- | --- | --- | --- |
| 版本漂移 schema | `requests_invalid/invalid_schema.json` | rc=1，`deterline.author-error/v1`，`code=validation` | `ValidationError`（中文 `schema 必须...`） |
| 未知 op | `requests_invalid/invalid_op.json` | rc=1，`code=validation` | `ValidationError`（`不支持 'no_such_op'`） |
| 未知模块 | `requests_invalid/invalid_module.json` | rc=1，`code=validation` | `ValidationError`（`module 必须...`） |
| 非法 JSON 语法 | `$WORK/broken.json`（临时生成） | rc=1，`code=invalid_json` | —（解析层拒绝） |
| NaN 常量 | `requests_invalid/invalid_nan.json` | rc=1，`code=invalid_json`（严格 JSON 拒绝） | `json.loads` 后模块抛中文 `ValidationError`（`非有限`） |
| 不安全路径 `../escape.yaml` | `requests_invalid/unsafe_project_path.json` | rc=1，`code=validation` | `ValidationError`（中文路径/分隔符拒绝） |
| 跨模块 op | 临时 Python 构造 | — | `ValidationError`（`不支持`） |
| 未知顶层键 | `$WORK/unknown_key.json`（临时生成） | rc=1，`code=validation` | `ValidationError`（`未知顶层字段`） |
| HTTP 失败 | `requests_invalid/invalid_op.json` POST `/api/authoring` | HTTP 400，`{"ok":false,"error":"中文...","code":...}` | 同上路由校验 |

## 6. 自动化证据与签收表

- [ ] 运行 §3 命令并记录实际输出/test 数；确认 `tests.test_authoring_samples tests.test_o2_step1` 全绿。
- [ ] 声明：自动化证据覆盖核心路由、CLI、HTTP 进程内冒烟、样例 JSON、文档一致性 + 2026-12-19 真实 Chrome 自动化 E2E（342 项检查；外层 24）+ 2026-12-20 真实 Chrome 自动化对比度/焦点顺序/ARIA/渲染 41/41 与 AX 树/200% 缩放/窄屏 18/18（外层 25）；**人工/辅助技术前台复验未做；未对真实 Steam/存档/仓库 `game.ios` 写入，UTMT 仅在 `/tmp` 副本沙箱执行（外层 25）；人工/AT 前台复验未做**；下列签收由执行者如实填写（自动化结果已填入）。

| 项目 | 记录 |
| --- | --- |
| 执行日期 / 执行人 | 2026-12-19 / ZCode 主代理（自动化 Chrome E2E；非人工） |
| Python 版本 / OS / 浏览器版本（若做前台） | Python 3.14.5 / macOS 26.6.2 arm64 / Google Chrome 159.0.8154.107（Playwright 1.60 headless）+ IAB 抽样 |
| `describe()` 50 op 自检结果 | 16+17+17=50；`/api/meta` authoring 与描述一致 |
| 全部 16 成功样例 CLI `--json` 结果与确定性/无路径检查 | 既有 `test_authoring_samples` 覆盖；E2E 逐一经文件输入执行，页面结果 JSON == API 响应，无本机路径 |
| 5 个失败请求 + 非法 JSON/NaN/不安全路径/跨模块/未知顶层结果 | 3 客户端拒绝（schema/module/nan）+ 2 HTTP 400（op/unsafe path）；手工非法 JSON/1e999/2MB/未知顶层均 fail-closed；无偏差 |
| 工作台 `/api/meta`、POST `/api/authoring` 200/400 结果 | 元信息 50 op；16 成功 200 ok、失败/越界 400 中文错误码；无偏差 |
| `tab-authoring` 真实浏览器交互（前台待验卡；未执行浏览器操作） | 自动化真实 Chrome E2E 342/342 通过（预设/模块 op/16 成功文件/5 失败/导出/复制/剪贴板/偏好恢复/2MB/键盘/375–1280 无溢出）；人工/AT 复验待验 |
| D04.39 walkthrough（读入→审查→构建→预览→恢复/撤销）结果与偏差 | CLI/JSON 级按 §4 可复跑；浏览器 E2E 已覆盖页面预览请求；真实磁盘恢复不在本批 |
| 清理结果（临时目录删除、工作台关闭、样例文件数 23、无真实文件触碰） | 临时目录 `/tmp/e2e_workbench` 与示例临时文件收尾清理；工作台 8765 停止；样例 23 文件未改；`defn.yaml` 哈希不变 |
| `tests.test_authoring_samples` + `tests.test_o2_step1` 实际测试数与结论 | 既有 18 tests + o2_step1 全绿；本批复跑全套 1257 OK skipped=6（见外层 24 复验记录） |
| 其他模块测试/偏差备注（`test_localization` 49 项通过） | D04 199 tests + Node 14；`test_workbench` 65 OK（含新增 favicon 断言） |
| 自动化补充 2026-12-20（对比度/焦点顺序/ARIA/渲染/AX 树/200% 缩放；外层 25） | Chrome 159 headless：对比度初始扫描 0 失败（authoring 42 节点最低 6.51、结果态 77 节点最低 6.51）；Tab 19 停靠焦点环全部可见；`project merge` 点击→结果 62.5 ms（结果 5,458 字符）；复核修复后 AX 树全量 155 可聚焦节点 0 无名、6 个可聚焦 `<pre>` 名称与可见标签一致、200% 缩放（640×450 CSS/DPR2）对比度 0 失败/无横向溢出/25 Tab 焦点环可见；修复 pre 命名、隐藏 file input 焦点环（`label.file-button` + `:focus-within`）与错误项 role=`button`；console/page error 0、无外部请求；人工/AT 复验待验 |
| 结论（通过/有条件通过/未通过） | 自动化真实浏览器：通过（342/342）；自动化 a11y/渲染/AX/缩放补充：通过（41/41、18/18）；人工/AT 前台复验：保留待验 |
