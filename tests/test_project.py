"""D04 创作流转后端测试：project.py 纯 JSON 多文件工程/版本/模板/批次。"""

import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import errors, project, storyline  # noqa: E402


CH1 = r"""rooms:
  start: room_ruins1
npcs:
  requester:
    room: start
    object: obj_npc_marker
    x: 220
    y: 280
    range: 60
    prompt: '* Help me? & &         Yes         No      \C '
    yes_text: '* Thank you./%%'
    no_text: '* Never mind./%%'
    once: true
order:
  - npc:requester
"""

CH2 = r"""rooms:
  nook: room_ruins2
npcs:
  receiver:
    room: nook
    object: obj_npc_marker
    x: 160
    y: 150
    range: 60
    prompt: '* Delivered./%%'
    once: true
states:
  persistence: session
  initial: idle
  idle:
  done:
    enter:
      npc: receiver
    require: idle
order:
  - npc:receiver
"""

MANIFEST = {
    "schema": project.PROJECT_SCHEMA,
    "patch_id": "det_test_two",
    "cjk": False,
    "chapters": ["one", "two"],
    "texts": ["en"],
    "assets": "assets/catalog.json",
}

TEXT_DOC = {
    "schema": project.TEXT_SCHEMA,
    "lang": "en",
    "entries": {
        "npcs.requester.prompt": "* Help me? & & Yes No \\C ",
        "npcs.receiver.prompt": "* Delivered./%%",
    },
}

ASSETS_DOC = ["room_ruins1", "room_ruins2", "obj_npc_marker",
              "unused_asset"]


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _base_files(manifest=None, texts=True, assets=True):
    man = copy.deepcopy(manifest or MANIFEST)
    files = {
        "project.json": _json(man),
        "chapters/one.yaml": CH1,
        "chapters/two.yaml": CH2,
    }
    if texts:
        files["texts/en.json"] = _json(TEXT_DOC)
    if assets:
        files["assets/catalog.json"] = _json(ASSETS_DOC)
    return files


def _req(op, **kwargs):
    req = {"schema": project.REQUEST_SCHEMA, "module": "project",
           "op": op}
    req.update(kwargs)
    return req


def _call(op, **kwargs):
    return project.handle_request(_req(op, **kwargs))


def _line_no(text, needle):
    for index, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return index
    raise AssertionError(f"未找到行: {needle!r}")


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TestManifestAndMerge(unittest.TestCase):

    def test_manifest_project_json_and_explicit_manifest(self):
        files = _base_files()
        result = _call("merge", files=files)
        self.assertTrue(result["ok"])
        self.assertEqual(result["schema"], project.MERGE_SCHEMA)
        self.assertEqual(result["patch_id"], "det_test_two")
        self.assertEqual(result["summary"]["rooms"], 2)
        self.assertEqual(result["summary"]["npcs"], 2)
        self.assertEqual(result["summary"]["states"], 2)
        # 显式 manifest 参数：files 中不含 project.json 也可读取
        no_manifest = {key: value for key, value in files.items()
                       if key != "project.json"}
        result2 = _call("merge", files=no_manifest, manifest=MANIFEST)
        self.assertEqual(result2["defn_sha256"], result["defn_sha256"])
        # 显式 manifest 与 project.json 不一致 → 拒绝
        bad_manifest = dict(MANIFEST, patch_id="det_other_project")
        with self.assertRaises(errors.ValidationError):
            _call("merge", files=files, manifest=bad_manifest)

    def test_manifest_unknown_field_rejected(self):
        bad = copy.deepcopy(MANIFEST)
        bad["extra_field"] = 1
        files = _base_files(manifest=bad)
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("merge", files=files)
        self.assertIn("未知字段", str(ctx.exception))

    def test_path_traversal_and_abs_paths_rejected(self):
        files = _base_files()
        files["../secret.txt"] = "x"
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("merge", files=files)
        self.assertIn("路径", str(ctx.exception))
        for bad_path in ("/etc/passwd", "a/../b", "a//b", "a\\b",
                         "~/x", "a\x01b", "a\nb"):
            files2 = _base_files()
            files2[bad_path] = "x"
            with self.assertRaises(errors.ValidationError):
                _call("merge", files=files2)
        bad_manifest = copy.deepcopy(MANIFEST)
        bad_manifest["chapters"] = [{"id": "one",
                                     "file": "chapters/../one.yaml"}]
        files3 = _base_files(manifest=bad_manifest)
        with self.assertRaises(errors.ValidationError):
            _call("merge", files=files3)

    def test_json_chapter_supported(self):
        manifest = {
            "schema": project.PROJECT_SCHEMA,
            "patch_id": "det_json_chapter",
            "cjk": False,
            "chapters": [{"id": "j", "file": "chapters/j.json"}],
        }
        chapter = {
            "rooms": {"a": "room_ruins1"},
            "npcs": {
                "n": {"room": "a", "object": "obj_npc_marker",
                      "x": 10, "y": 20, "prompt": "* Hi./%%"},
            },
            "order": ["npc:n"],
        }
        files = {"project.json": _json(manifest),
                 "chapters/j.json": _json(chapter)}
        result = _call("merge", files=files)
        self.assertEqual(result["patch_id"], "det_json_chapter")
        self.assertEqual(result["summary"]["npcs"], 1)
        storyline._read_definition_v2(result["merged_defn_text"])

    def test_merge_equivalent_to_single_definition_and_normalized(self):
        files = _base_files()
        merged = _call("merge", files=files)
        eq = _call("merge", files=files,
                   single_defn_text=merged["merged_defn_text"])
        self.assertTrue(eq["equivalent_to"]["checked"])
        self.assertTrue(eq["equivalent_to"]["equal"], eq["equivalent_to"])
        self.assertEqual(eq["equivalent_to"]["differences"], [])
        # 注释/空白不影响归一化等价
        decorated = "# 注释\n\n" + merged["merged_defn_text"] + "\n# tail\n"
        eq2 = _call("merge", files=files, single_defn_text=decorated)
        self.assertTrue(eq2["equivalent_to"]["equal"])
        # 字段变化可检出
        changed = merged["merged_defn_text"].replace(
            "* Delivered./%%", "* Changed./%%")
        eq3 = _call("merge", files=files, single_defn_text=changed)
        self.assertFalse(eq3["equivalent_to"]["equal"])
        self.assertTrue(eq3["equivalent_to"]["differences"])
        # 显式 null 可选字段按省略处理
        eq4 = _call("merge", files=files, single_defn_text=None)
        self.assertFalse(eq4["equivalent_to"]["checked"])
        self.assertIsNone(eq4["equivalent_to"]["equal"])

    def test_merge_rejects_duplicate_id(self):
        files = _base_files()
        ch_dup = CH2.replace(
            "rooms:\n  nook: room_ruins2",
            "rooms:\n  nook: room_ruins2\n  start: room_ruins2")
        files["chapters/two.yaml"] = ch_dup
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("merge", files=files)
        issues = getattr(ctx.exception, "issues", [])
        self.assertTrue(any(item["code"] == "duplicate_id"
                            and item["field"] == "rooms.start"
                            for item in issues), issues)
        self.assertIn("重复", str(ctx.exception))

    def test_merge_rejects_cross_chapter_reference(self):
        files = _base_files()
        files["chapters/two.yaml"] = CH2.replace(
            "room: nook", "room: start")
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("merge", files=files)
        issues = getattr(ctx.exception, "issues", [])
        self.assertTrue(any(item["code"] == "cross_chapter_reference"
                            for item in issues), issues)
        # order 跨章引用同样 fail-closed
        files2 = _base_files()
        files2["chapters/two.yaml"] = CH2.replace(
            "  - npc:receiver", "  - npc:requester\n  - npc:receiver")
        with self.assertRaises(errors.ValidationError) as ctx2:
            _call("merge", files=files2)
        self.assertTrue(any(item["code"] == "cross_chapter_reference"
                            for item in getattr(ctx2.exception, "issues", [])))

    def test_merge_rejects_order_duplicate_and_initial_errors(self):
        files = _base_files()
        files["chapters/one.yaml"] = CH1.replace(
            "  - npc:requester",
            "  - npc:requester\n  - npc:requester")
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("merge", files=files)
        self.assertTrue(any(item["code"] == "duplicate_order_ref"
                            for item in getattr(ctx.exception, "issues", [])))
        files2 = _base_files()
        files2["chapters/two.yaml"] = CH2.replace("  initial: idle\n", "")
        with self.assertRaises(errors.ValidationError) as ctx2:
            _call("merge", files=files2)
        self.assertTrue(any(item["code"] == "states_initial_missing"
                            for item in getattr(ctx2.exception, "issues", [])))
        files3 = _base_files()
        files3["chapters/two.yaml"] = CH2.replace(
            "initial: idle", "initial: ghost_state")
        with self.assertRaises(errors.ValidationError) as ctx3:
            _call("merge", files=files3)
        self.assertTrue(any(item["code"] == "states_initial_invalid"
                            for item in getattr(ctx3.exception, "issues", [])))

    def test_merge_rejects_unknown_reference(self):
        files = _base_files()
        files["chapters/one.yaml"] = CH1.replace(
            "room: start", "room: missing_room")
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("merge", files=files)
        self.assertTrue(any(item["code"] == "unknown_reference"
                            for item in getattr(ctx.exception, "issues", [])))


class TestSourceRefsAndPartialValidate(unittest.TestCase):

    def test_source_refs_file_line_field(self):
        files = _base_files()
        result = _call("source_refs", files=files)
        refs = {item["ref"]: item for item in result["refs"]}
        self.assertEqual(
            refs["rooms.start"]["file"], "chapters/one.yaml")
        self.assertEqual(
            refs["rooms.start"]["line"],
            _line_no(CH1, "  start: room_ruins1"))
        self.assertEqual(
            refs["npcs.requester"]["line"],
            _line_no(CH1, "  requester:"))
        self.assertEqual(
            refs["npcs.requester.prompt"]["line"],
            _line_no(CH1, "    prompt:"))
        self.assertEqual(
            refs["order[0]"]["line"],
            _line_no(CH1, "  - npc:requester"))
        self.assertEqual(
            refs["texts.en.npcs.requester.prompt"]["file"],
            "texts/en.json")
        self.assertEqual(
            refs["texts.en.npcs.requester.prompt"]["line"],
            _line_no(_json(TEXT_DOC), '"npcs.requester.prompt"'))
        for item in result["refs"]:
            self.assertEqual(
                {"ref", "file", "line", "field"} - set(item), set())
            self.assertIn(item["file"],
                          {"chapters/one.yaml", "chapters/two.yaml",
                           "texts/en.json"})
        self.assertEqual(result["missing_line_refs"], [])

    def test_partial_validate_local_changed_chapter(self):
        files = _base_files()
        bad_files = dict(files)
        bad_files["chapters/one.yaml"] = CH1.replace(
            "room: start", "room: nook")
        result = _call("partial_validate", files=bad_files,
                       changed_files=["chapters/one.yaml"])
        self.assertFalse(result["valid"])
        error = next(item for item in result["errors"]
                     if item["code"] == "cross_chapter_reference")
        self.assertEqual(error["file"], "chapters/one.yaml")
        self.assertEqual(error["field"], "npcs.requester.room")
        self.assertEqual(error["line"],
                         _line_no(CH1, "room: start"))
        self.assertEqual([item["chapter"]
                          for item in result["reused_chapters"]], ["two"])
        counts = result["reused_chapters"][0]["counts"]
        self.assertEqual(counts["npcs"], 1)
        self.assertEqual(counts["states"], 2)

        ok = _call("partial_validate", files=files,
                   changed_files=["chapters/one.yaml"])
        self.assertTrue(ok["valid"])
        self.assertEqual(ok["errors"], [])

    def test_partial_validate_text_cross_file_reference(self):
        files = _base_files()
        text_doc = copy.deepcopy(TEXT_DOC)
        text_doc["entries"]["npcs.missing.prompt"] = "orphan"
        bad_files = dict(files)
        bad_files["texts/en.json"] = _json(text_doc)
        result = _call("partial_validate", files=bad_files,
                       changed_files=["texts/en.json"])
        self.assertFalse(result["valid"])
        self.assertTrue(any(item["code"] == "missing_reference"
                            and item["file"] == "texts/en.json"
                            and item["field"] == "npcs.missing.prompt"
                            for item in result["errors"]), result["errors"])
        missing = _call("partial_validate", files=files,
                        changed_files=["chapters/nope.yaml"])
        self.assertFalse(missing["valid"])
        self.assertEqual(missing["errors"][0]["code"], "missing_file")


class TestTemplateAndDuplicates(unittest.TestCase):

    def test_extract_template_parameters_and_resource_refs(self):
        result = _call("extract_template", files=_base_files())
        names = {item["name"] for item in result["parameters"]}
        self.assertIn("patch_id", names)
        self.assertIn("rooms.start.name", names)
        self.assertIn("rooms.start.alias", names)
        self.assertIn("npcs.requester.id", names)
        self.assertIn("npcs.requester.text.prompt", names)
        for param in result["parameters"]:
            self.assertTrue(param["placeholder"])
            self.assertIn("original", param)
            self.assertIn("source", param)
        self.assertIn("project.json", result["template_project_files"])
        self.assertIn("chapters/template.yaml",
                      result["template_project_files"])
        self.assertNotIn("det_test_two",
                         result["template_project_files"]["project.json"])
        resources = {(item["kind"], item["id"]): item
                     for item in result["resource_refs"]}
        self.assertIn(("object", "obj_npc_marker"), resources)
        self.assertIn(("room", "room_ruins1"), resources)
        refs = [ref["ref"] for ref in
                resources[("object", "obj_npc_marker")]["references"]]
        self.assertIn("npcs.requester.object", refs)

    def test_duplicates_classifies_reuse_and_conflict(self):
        ch = r"""rooms:
  start: room_ruins1
npcs:
  a:
    room: start
    object: obj_npc_marker
    x: 10
    y: 20
    prompt: '* Reuse line./%%'
  b:
    room: start
    object: obj_npc_marker
    x: 30
    y: 40
    prompt: '* Conflict line./%%'
  c:
    room: start
    object: obj_npc_marker
    x: 50
    y: 60
    prompt: '* Conflict line./%%'
order:
  - npc:a
  - npc:b
  - npc:c
"""
        manifest = {
            "schema": project.PROJECT_SCHEMA,
            "patch_id": "det_dups_text",
            "cjk": False,
            "chapters": ["main"],
            "texts": ["en"],
        }
        text_doc = {
            "schema": project.TEXT_SCHEMA, "lang": "en",
            "entries": {
                "npcs.a.prompt": "* Reuse line./%%",
                "npcs.b.prompt": "* Unrelated./%%",
            },
        }
        files = {"project.json": _json(manifest),
                 "chapters/main.yaml": ch,
                 "texts/en.json": _json(text_doc)}
        result = _call("duplicates", files=files)
        self.assertEqual(
            result["same_text"]["intentional_reuse"]["count"], 1)
        reuse = result["same_text"]["intentional_reuse"]["items"][0]
        self.assertEqual(reuse["reason"], "same_node_same_field")
        self.assertEqual(reuse["occurrences"], 2)
        self.assertEqual(result["same_text"]["conflict"]["count"], 1)
        conflict = result["same_text"]["conflict"]["items"][0]
        self.assertEqual(conflict["reason"], "different_nodes")
        self.assertEqual(conflict["text"], "* Conflict line./%%")
        self.assertTrue(conflict["suggestion"])

    def test_duplicates_reports_same_and_cross_table_ids(self):
        ch1 = r"""rooms:
  shared: room_ruins1
npcs:
  a:
    room: shared
    object: obj_npc_marker
    x: 10
    y: 20
    prompt: '* A./%%'
order:
  - npc:a
"""
        ch2 = r"""rooms:
  shared: room_ruins2
npcs:
  a:
    room: shared
    object: obj_npc_marker
    x: 30
    y: 40
    prompt: '* B./%%'
  shared:
    room: shared
    object: obj_npc_marker
    x: 50
    y: 60
    prompt: '* C./%%'
order:
  - npc:a
  - npc:shared
"""
        manifest = {
            "schema": project.PROJECT_SCHEMA,
            "patch_id": "det_dups_ids",
            "cjk": False,
            "chapters": ["c1", "c2"],
        }
        files = {"project.json": _json(manifest),
                 "chapters/c1.yaml": ch1,
                 "chapters/c2.yaml": ch2}
        result = _call("duplicates", files=files)
        same = result["id_duplicates"]["same_table"]["items"]
        same_keys = {(item["table"], item["id"]) for item in same}
        self.assertIn(("rooms", "shared"), same_keys)
        self.assertIn(("npcs", "a"), same_keys)
        cross = result["id_duplicates"]["cross_table"]["items"]
        self.assertTrue(any(item["id"] == "shared"
                            and item["tables"] == ["npcs", "rooms"]
                            for item in cross), cross)
        self.assertEqual(result["id_duplicates"]["total"],
                         len(same) + len(cross))


class TestDiffBaselineCompare(unittest.TestCase):

    def _project_a(self):
        return _base_files()

    def _project_b(self):
        man = copy.deepcopy(MANIFEST)
        man["chapters"] = ["one", "two_b"]
        files = {
            "project.json": _json(man),
            "chapters/one.yaml": CH1.replace(
                "* Help me?", "* Please help me?"),
            "chapters/two_b.yaml": CH2,
            "texts/en.json": _json({
                "schema": project.TEXT_SCHEMA, "lang": "en",
                "entries": {
                    "npcs.requester.prompt": "* Please help me? & & Yes "
                                            "No \\C ",
                    "npcs.receiver.prompt": "* Delivered./%%",
                },
            }),
            "assets/catalog.json": _json(ASSETS_DOC),
        }
        return files

    def test_diff_projects_chapter_rename_text_and_package(self):
        files_a = self._project_a()
        files_b = self._project_b()
        result = _call("diff_projects", files_a=files_a, files_b=files_b)
        self.assertEqual(result["schema"], project.DIFF_SCHEMA)
        self.assertEqual(result["mode"], "project->project")
        renamed = result["chapters"]["renamed"]
        self.assertTrue(any(item["from"] == "two"
                            and item["to"] == "two_b"
                            for item in renamed), renamed)
        self.assertIn("requester", result["nodes"]["npcs"]["modified"])
        self.assertEqual(result["texts"]["summary"]["changed"], 2)
        changed_keys = {item["key"] for item in result["texts"]["changed"]}
        self.assertEqual(changed_keys, {
            "npcs.requester.prompt",
            "texts.en.npcs.requester.prompt",
        })
        package = result["change_package"]
        self.assertEqual(package["schema"],
                         project.CHANGE_PACKAGE_SCHEMA)
        self.assertEqual(package["base_sha256"],
                         _call("merge", files=files_a)["snapshot_sha256"])
        self.assertEqual(package["defn_sha256"],
                         _call("merge", files=files_b)["defn_sha256"])
        self.assertTrue(project.verify_change_package(package)["valid"])
        ops = {item["op"] for item in package["operations"]}
        self.assertIn("chapter.rename", ops)
        self.assertIn("node.modify", ops)
        self.assertIn("text.change", ops)
        # 确定性：重复调用字节级一致
        again = _call("diff_projects", files_a=files_a, files_b=files_b)
        self.assertEqual(project._canonical_json(result),
                         project._canonical_json(again))
        tampered = copy.deepcopy(package)
        tampered["operations"].append({"op": "fake"})
        self.assertFalse(project.verify_change_package(tampered)["valid"])

    def test_diff_node_rename_and_reference_rename(self):
        ch_a = r"""rooms:
  hall: room_ruins1
npcs:
  old_npc:
    room: hall
    object: obj_npc_marker
    x: 10
    y: 20
    prompt: '* Hi./%%'
order:
  - npc:old_npc
"""
        ch_b = ch_a.replace("old_npc", "new_npc")
        man_a = {"schema": project.PROJECT_SCHEMA,
                 "patch_id": "det_rename_node", "cjk": False,
                 "chapters": ["main"]}
        man_b = copy.deepcopy(man_a)
        files_a = {"project.json": _json(man_a),
                   "chapters/main.yaml": ch_a}
        files_b = {"project.json": _json(man_b),
                   "chapters/main.yaml": ch_b}
        result = _call("diff_projects", files_a=files_a, files_b=files_b)
        renamed = result["nodes"]["npcs"]["renamed"]
        self.assertEqual(renamed[0]["from"], "old_npc")
        self.assertEqual(renamed[0]["to"], "new_npc")
        self.assertTrue(any(item["path_before"] == "npcs.old_npc.room"
                            and item["path_after"] == "npcs.new_npc.room"
                            for item in result["references"]["renamed"]),
                        result["references"])
        self.assertIn("reference.rename",
                      {item["op"]
                       for item in result["change_package"]["operations"]})

    def test_diff_project_vs_single_definition(self):
        files_a = self._project_a()
        merged = _call("merge", files=files_a)
        result = _call("diff_projects", files=files_a,
                       single_defn_text=merged["merged_defn_text"])
        self.assertEqual(result["mode"], "project->defn")
        self.assertEqual(result["summary"]["nodes_added"], 0)
        self.assertEqual(result["summary"]["nodes_removed"], 0)
        self.assertEqual(result["change_package"]["schema"],
                         project.CHANGE_PACKAGE_SCHEMA)
        self.assertTrue(project.verify_change_package(
            result["change_package"])["valid"])

    def test_compare_versions_preserves_identity(self):
        files_a = self._project_a()
        files_b = self._project_b()
        result = _call("compare_versions", versions=[
            {"version": "v1", "files": files_a},
            {"version": "v2", "files": files_b},
        ])
        self.assertTrue(result["preserved_identity"])
        self.assertEqual(result["identity"]["patch_id"], "det_test_two")
        self.assertEqual(result["from_version"], {"version": "v1"})
        self.assertEqual(result["to_version"], {"version": "v2"})
        self.assertEqual(result["schema"], project.COMPARE_VERSIONS_SCHEMA)
        other = copy.deepcopy(files_b)
        man = json.loads(other["project.json"])
        man["patch_id"] = "det_other"
        other["project.json"] = _json(man)
        with self.assertRaises(errors.ValidationError):
            _call("compare_versions", versions=[
                {"files": files_a}, {"files": other}])

    def test_check_import_baseline_success_and_failures(self):
        files_a = self._project_a()
        files_b = self._project_b()
        diff = _call("diff_projects", files_a=files_a, files_b=files_b)
        package = diff["change_package"]
        ok = _call("check_import_baseline", files=files_a,
                   change_package=package)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["classification"], "ok")
        self.assertFalse(ok["applied"])
        self.assertTrue(all(item["match"] for item in ok["checks"]))
        # 错误基线（当前工程与包基线不一致）→ 需要重建
        bad_current = copy.deepcopy(files_a)
        bad_current["chapters/one.yaml"] = CH1.replace(
            "* Help me?", "* Different baseline?")
        bad = _call("check_import_baseline", files=bad_current,
                    change_package=package)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["classification"], "needs_rebuild")
        self.assertTrue(bad["requires_rebuild"])
        self.assertFalse(bad["applied"])
        self.assertIn("base_sha256", bad["failed_checks"])
        # 包体哈希被改 → 完整性失败，不静默应用
        tampered = copy.deepcopy(package)
        tampered["operations"].append({"op": "tampered"})
        corrupt = _call("check_import_baseline", files=files_a,
                        change_package=tampered)
        self.assertFalse(corrupt["ok"])
        self.assertIn("package_sha256", corrupt["failed_checks"])
        self.assertTrue(corrupt["requires_rebuild"])
        # 目标定义不匹配（包基线正确但 incoming 不同）→ 人工取舍
        incoming_bad = copy.deepcopy(files_b)
        incoming_bad["chapters/one.yaml"] = files_b["chapters/one.yaml"].replace(
            "* Please help me?", "* Unrelated target?")
        manual = _call("check_import_baseline", files=files_a,
                       incoming_files=incoming_bad,
                       change_package=package)
        self.assertFalse(manual["ok"])
        self.assertEqual(manual["classification"],
                         "needs_manual_reconciliation")
        self.assertTrue(manual["requires_manual_reconciliation"])
        # 仅提供 incoming 时不得判定基线 ok（必须提供当前工程/定义）
        with self.assertRaises(errors.ValidationError):
            _call("check_import_baseline", incoming_files=files_b,
                  change_package=package)
        # 篡改 base_sha256 并重算 package_sha256 → 当前工程不匹配必须报失败
        bad_base_pkg = copy.deepcopy(package)
        bad_base_pkg["base_sha256"] = "0" * 64
        bad_base_pkg["package_sha256"] = project._sha256_obj(
            {k: v for k, v in bad_base_pkg.items() if k != "package_sha256"})
        bad_base = _call("check_import_baseline", files=files_a,
                         change_package=bad_base_pkg)
        self.assertFalse(bad_base["ok"])
        self.assertEqual(bad_base["classification"], "needs_rebuild")
        self.assertIn("base_sha256", bad_base["failed_checks"])
        # 非法 base_kind 不得跳过基线与完整性校验
        bad_kind_pkg = copy.deepcopy(package)
        bad_kind_pkg["base_kind"] = "whatever"
        bad_kind_pkg["package_sha256"] = project._sha256_obj(
            {k: v for k, v in bad_kind_pkg.items() if k != "package_sha256"})
        bad_kind = _call("check_import_baseline", files=files_a,
                         change_package=bad_kind_pkg)
        self.assertFalse(bad_kind["ok"])
        self.assertIn("package_sha256", bad_kind["failed_checks"])
        self.assertTrue(bad_kind["requires_rebuild"])
        # 缺少 package_sha256 必须 fail-closed
        no_sha = copy.deepcopy(package)
        no_sha.pop("package_sha256")
        with self.assertRaises(errors.ValidationError):
            _call("check_import_baseline", files=files_a,
                  change_package=no_sha)
        # verify_change_package 必须校验结构必需字段，不能只看哈希
        self.assertFalse(project.verify_change_package({
            "schema": project.CHANGE_PACKAGE_SCHEMA,
            "package_sha256": "0" * 64})["valid"])


class TestApprovalBatchSubproject(unittest.TestCase):

    def test_approval_marks_approved_pending_stale(self):
        files = _base_files()
        initial = _call("approval_marks", files=files)
        version = initial["index"]["nodes"]["npcs.requester"][
            "current_version"]
        result = _call(
            "approval_marks", files=files,
            marks={
                "npcs.requester": {"status": "approved",
                                   "version": version},
                "npcs.receiver": {"status": "approved",
                                  "version": "0" * 64},
                "chapters/one.yaml": "approved",
            },
            pending=["rooms.nook"],
        )
        nodes = {item["ref"]: item for item in result["nodes"]}
        self.assertEqual(nodes["npcs.requester"]["status"], "approved")
        self.assertEqual(nodes["npcs.receiver"]["status"], "pending")
        self.assertEqual(nodes["npcs.receiver"]["reason"], "stale_version")
        self.assertTrue(nodes["npcs.receiver"]["stale"])
        self.assertEqual(nodes["rooms.nook"]["status"], "pending")
        self.assertEqual(nodes["rooms.nook"]["reason"], "explicit_pending")
        files_map = {item["ref"]: item for item in result["files"]}
        self.assertEqual(files_map["chapters/one.yaml"]["status"],
                         "approved")
        self.assertEqual(result["index"]["nodes"]["npcs.requester"][
            "status"], "approved")
        self.assertEqual(result["summary"]["stale_marks"], 1)
        self.assertEqual(result["summary"]["nodes"]["approved"], 1)

    def test_batch_replace_preview_does_not_mutate_and_apply_returns_new(
            self):
        files = _base_files()
        snapshot = copy.deepcopy(files)
        preview = _call("batch_replace", files=files,
                        scope="room_graph", old="room_ruins1",
                        new="room_new")
        self.assertTrue(preview["preview_only"])
        self.assertEqual(preview["matches_count"], 1)
        match = preview["matches"][0]
        self.assertEqual(match["file"], "chapters/one.yaml")
        self.assertEqual(match["line"], _line_no(CH1, "  start:"))
        self.assertEqual(match["before"], "room_ruins1")
        self.assertEqual(match["after"], "room_new")
        self.assertNotIn("files", preview)
        self.assertEqual(files, snapshot)  # 输入未被修改
        self.assertEqual(preview["version_records"][0]["before_sha256"],
                         _sha(CH1))
        applied = _call("batch_replace", files=files,
                        scope="room_graph", old="room_ruins1",
                        new="room_new", preview_only=False)
        self.assertFalse(applied["preview_only"])
        self.assertIn("files", applied)
        self.assertNotEqual(applied["files"]["chapters/one.yaml"], CH1)
        self.assertIn("room_new", applied["files"]["chapters/one.yaml"])
        self.assertNotIn("room_new",
                         applied["files"]["chapters/two.yaml"])
        self.assertEqual(files, snapshot)  # apply 也不修改输入
        merged = _call("merge", files=applied["files"])
        self.assertNotIn("room_ruins1", merged["merged_defn_text"])
        # preview_only 显式 null 按默认 true
        null_preview = _call("batch_replace", files=files,
                             scope="room_graph", old="room_ruins1",
                             new="room_new", preview_only=None)
        self.assertTrue(null_preview["preview_only"])
        # 零匹配明确提示
        zero = _call("batch_replace", files=files,
                     scope="room_graph", old="DOES_NOT_EXIST",
                     new="x")
        self.assertFalse(zero["matched"])
        self.assertEqual(zero["matches_count"], 0)
        self.assertIn("零匹配", zero["message"])
        zero_apply = _call("batch_replace", files=files,
                           scope="room_graph", old="DOES_NOT_EXIST",
                           new="x", preview_only=False)
        self.assertEqual(zero_apply["files"], files)

    def test_batch_replace_text_table_and_field_filter(self):
        files = _base_files()
        preview = _call("batch_replace", files=files, scope="texts",
                        old="Delivered", new="Received")
        self.assertEqual(preview["matches_count"], 1)
        match = preview["matches"][0]
        self.assertEqual(match["file"], "texts/en.json")
        self.assertEqual(match["field"], "npcs.receiver.prompt")
        self.assertEqual(match["line"],
                         _line_no(_json(TEXT_DOC), '"npcs.receiver.prompt"'))
        applied = _call("batch_replace", files=files, scope="texts",
                        old="Delivered", new="Received",
                        preview_only=False)
        new_text = applied["files"]["texts/en.json"]
        self.assertIn("Received", new_text)
        # 字段定向：只替换 object 字段
        graph = _call("batch_replace", files=files, scope="room_graph",
                      old="obj_npc_marker", new="obj_npc_alt",
                      fields=["object"])
        self.assertEqual(graph["matches_count"], 2)
        self.assertTrue(all(item["key"] == "object"
                            for item in graph["matches"]))

    def test_extract_subproject_scope_prefix_and_conflicts(self):
        files = _base_files()
        result = _call("extract_subproject", files=files,
                       chapters=["one"], id_prefix="sub_",
                       namespace="submod")
        self.assertEqual(result["import_scope"]["mode"], "chapters")
        self.assertEqual(result["import_scope"]["id_prefix"], "sub_")
        self.assertEqual(result["subproject_manifest"]["chapters"],
                         ["sub_one"])
        self.assertIn("chapters/sub_one.yaml", result["subproject_files"])
        self.assertIn("sub_requester", result["subproject_defn_text"])
        self.assertIn("room_ruins1", result["subproject_defn_text"])
        self.assertTrue(result["parent_check"]["ok"])
        self.assertEqual(result["import_check"]["checked"], False)
        # 节点范围 + 依赖闭包
        node_result = _call("extract_subproject", files=files,
                            nodes=["npcs.receiver"])
        scope = node_result["import_scope"]
        self.assertEqual(scope["mode"], "nodes")
        self.assertIn("npcs.receiver", scope["nodes"])
        self.assertIn("rooms.nook", scope["nodes"])
        self.assertEqual(scope["dependencies_added"], ["rooms.nook"])
        # 无前缀导入宿主同名 → 冲突检查
        conflict = _call("extract_subproject", files=files,
                         chapters=["one"], host_files=files)
        self.assertFalse(conflict["import_check"]["ok"])
        kinds = {item["kind"] for item in conflict["import_check"]["conflicts"]}
        self.assertIn("chapters", kinds)
        self.assertIn("npcs", kinds)
        helper = project.check_subproject_import(
            files, result["subproject_files"],
            sub_manifest=result["subproject_manifest"])
        self.assertTrue(helper["ok"])

    def test_template_version_impact_migrations(self):
        files = _base_files()
        old_tpl = {
            "schema": project.TEMPLATE_SCHEMA,
            "version": "v1",
            "parameters": [
                {"name": "npcs.requester.text.legacy_prompt",
                 "kind": "text", "targets": ["npcs.requester"],
                 "placeholder": "param_old_prompt"},
                {"name": "npcs.requester.id", "kind": "npc_id",
                 "targets": ["npcs.requester"],
                 "placeholder": "param_npc_id_1"},
                {"name": "npcs.requester.old_flag", "kind": "text",
                 "targets": ["npcs.requester"],
                 "placeholder": "param_old_flag"},
            ],
            "resource_refs": [
                {"kind": "object", "id": "obj_old", "references": []},
            ],
        }
        new_tpl = {
            "schema": project.TEMPLATE_SCHEMA,
            "version": "v2",
            "parameters": [
                {"name": "npcs.requester.text.prompt",
                 "kind": "text", "targets": ["npcs.requester"],
                 "placeholder": "param_new_prompt", "required": True,
                 "migrates_from": ["npcs.requester.text.legacy_prompt"]},
                {"name": "npcs.requester.id", "kind": "npc_id",
                 "targets": ["npcs.requester"],
                 "placeholder": "param_npc_id_1"},
                {"name": "npcs.requester.text.emote", "kind": "text",
                 "targets": ["npcs.requester"],
                 "placeholder": "param_new_emote", "required": True},
            ],
            "resource_refs": [
                {"kind": "object", "id": "obj_npc_marker",
                 "references": []},
            ],
        }
        result = _call("template_version_impact", files=files,
                       old_template=old_tpl, new_template=new_tpl,
                       accepted_migrations=["npcs.requester.text.emote"])
        affected = {item["ref"]: item for item in result["affected_nodes"]}
        self.assertIn("npcs.requester", affected)
        self.assertIn("parameter_renamed", affected["npcs.requester"]["reasons"])
        self.assertIn("parameter_removed", affected["npcs.requester"]["reasons"])
        self.assertIn("parameter_added",
                      affected["npcs.requester"]["reasons"])
        self.assertFalse({item["ref"] for item in result["affected_nodes"]
                          if item["kind"] == "project"})
        changes = result["parameter_changes"]
        self.assertEqual(changes["renamed"], [{
            "from": "npcs.requester.text.legacy_prompt",
            "to": "npcs.requester.text.prompt"}])
        self.assertIn("npcs.requester.old_flag", changes["removed"])
        self.assertIn("npcs.requester.text.emote", changes["added"])
        migrations = result["migrations"]
        self.assertTrue(any(item["action"] == "rename_parameter"
                            and item["acceptable"]
                            for item in migrations), migrations)
        self.assertTrue(any(item["action"] == "drop_or_keep_manual"
                            and not item["acceptable"]
                            for item in migrations), migrations)
        self.assertTrue(any(item["parameter"] == "npcs.requester.text.emote"
                            and item["accepted"]
                            for item in result["accepted_migrations"]))
        deps = result["dependency_changes"]
        self.assertEqual([item["id"] for item in deps["added"]],
                         ["obj_npc_marker"])
        self.assertEqual([item["id"] for item in deps["removed"]],
                         ["obj_old"])

    def test_unused_assets_closure_and_sources(self):
        result = _call("unused_assets", files=_base_files())
        self.assertTrue(result["read_only"])
        self.assertEqual(result["unused_ids"], ["unused_asset"])
        self.assertEqual(result["unused_assets"][0]["referenced_by"], [])
        referenced = {item["id"]: item
                      for item in result["referenced_assets"]}
        refs = [ref["ref"] for ref in
                referenced["room_ruins1"]["referenced_by"]]
        self.assertIn("rooms.start", refs)
        refs2 = [ref["ref"] for ref in
                 referenced["obj_npc_marker"]["referenced_by"]]
        self.assertIn("npcs.requester.object", refs2)
        self.assertEqual(result["summary"]["unused"], 1)
        # 显式 asset_ids 列表（旧调用形态）
        custom = _call("unused_assets", files=_base_files(),
                       asset_ids=["room_ruins1", "unused_two"])
        self.assertIn("unused_two", custom["unused_ids"])


class TestDrillThreeInputsRoundtripDeterminism(unittest.TestCase):

    def test_chapter_import_drill_equal_and_new_chapter(self):
        files = _base_files()
        subset_manifest = {
            "schema": project.PROJECT_SCHEMA,
            "patch_id": "det_test_two",
            "cjk": False,
            "chapters": ["one"],
        }
        subset = {"project.json": _json(subset_manifest),
                  "chapters/one.yaml": CH1}
        drill = _call("chapter_import_drill", files=files, subset=subset)
        self.assertTrue(drill["import"]["ok"])
        self.assertEqual(drill["import"]["replaced_chapters"], ["one"])
        self.assertTrue(drill["plan_equivalence"][
            "full_before_vs_after_equal"])
        self.assertTrue(drill["plan_equivalence"][
            "subset_chapter_matches_full"])
        self.assertTrue(drill["plan_equivalence"]["order_preserved"])
        self.assertGreater(drill["unchanged_reference_count"], 0)
        # 新章节导入：增章、计划不等价
        ch3 = r"""rooms:
  attic: room_ruins4
npcs:
  ghost:
    room: attic
    object: obj_npc_marker
    x: 100
    y: 100
    prompt: '* Boo./%%'
order:
  - npc:ghost
"""
        subset_new_manifest = copy.deepcopy(subset_manifest)
        subset_new_manifest["chapters"] = ["three"]
        subset_new = {"project.json": _json(subset_new_manifest),
                      "chapters/three.yaml": ch3}
        drill2 = _call("chapter_import_drill", files=files,
                       subset=subset_new)
        self.assertTrue(drill2["import"]["ok"])
        self.assertEqual(drill2["import"]["added_chapters"], ["three"])
        self.assertIsNotNone(drill2["full_after"])
        self.assertFalse(drill2["plan_equivalence"][
            "full_before_vs_after_equal"])
        # 冲突章节（新章与既有节点 ID 重复）→ 演练报告错误而非静默合并
        conflict_ch = ch3.replace("attic: room_ruins4",
                                  "attic: room_ruins4\n  start: room_ruins4")
        conflict_ch = conflict_ch.replace("  ghost:\n", "  requester:\n")
        conflict_ch = conflict_ch.replace("  - npc:ghost", "  - npc:requester")
        subset_conflict = {"project.json": _json(subset_new_manifest),
                           "chapters/three.yaml": conflict_ch}
        drill3 = _call("chapter_import_drill", files=files,
                       subset=subset_conflict)
        self.assertFalse(drill3["import"]["ok"])
        self.assertIsNone(drill3["full_after"])
        self.assertTrue(drill3["import"]["errors"])

    def test_build_from_three_inputs(self):
        roles = {
            "roles": [
                {"id": "greeter", "room": "hall",
                 "object": "obj_npc_marker", "x": 100, "y": 200},
                {"id": "keeper", "room": "garden",
                 "object": "obj_npc_marker", "x": 80, "y": 120},
            ],
        }
        route = {
            "patch_id": "det_three_inputs",
            "rooms": {"hall": "room_ruins1", "garden": "room_ruins2"},
            "doors": {
                "to_garden": {
                    "from": "hall", "to": "garden",
                    "x": 150, "y": 80, "spawn_x": 150, "spawn_y": 190,
                },
            },
            "states": {
                "persistence": "session",
                "initial": "idle",
                "idle": None,
                "done": {
                    "enter": {"npc": "greeter", "answer": "yes"},
                    "require": "idle",
                },
            },
        }
        lang = {
            "zh": {
                "greeter": {
                    "prompt": "* 你好？& &         Yes         No      \\C ",
                    "yes_text": "* 好。/%%",
                    "no_text": "* 不。/%%",
                },
                "keeper": {"prompt": "* 再见。/%%"},
            },
            "en": {
                "greeter": {
                    "prompt": "* Hi? & &         Yes         No      \\C ",
                    "yes_text": "* Yes./%%",
                    "no_text": "* No./%%",
                },
                "keeper": {"prompt": "* Bye./%%"},
            },
        }
        result = _call("build_from_three_inputs", roles=roles,
                       route=route, lang=lang, primary_lang="zh")
        self.assertEqual(result["schema"], project.THREE_INPUTS_SCHEMA)
        self.assertEqual(result["primary_lang"], "zh")
        self.assertEqual(result["languages"], ["en", "zh"])
        self.assertIn("project.json", result["project_files"])
        self.assertIn("chapters/main.yaml", result["project_files"])
        self.assertIn("texts/zh.json", result["project_files"])
        self.assertIn("texts/en.json", result["project_files"])
        self.assertIn("你好", result["merged_defn_text"])
        codes = {item["code"] for item in result["diagnostics"]}
        self.assertIn("order_auto_generated", codes)
        # 生成结果经同一合并路径复检一致
        recheck = _call("merge", files=result["project_files"])
        self.assertEqual(recheck["defn_sha256"], result["defn_sha256"])
        self.assertEqual(recheck["summary"]["doors"], 1)
        # 缺少选择分支文本 → 一致性错误（ValidationError）
        bad_lang = copy.deepcopy(lang)
        bad_lang["zh"]["greeter"].pop("yes_text")
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("build_from_three_inputs", roles=roles, route=route,
                  lang=bad_lang, primary_lang="zh")
        self.assertIn("一致性", str(ctx.exception))

    def test_build_from_three_inputs_key_order_stable(self):
        roles = {"roles": {
            "zeta": {"room": "hall", "object": "obj_npc_marker",
                     "x": 100, "y": 200},
            "alpha": {"room": "garden", "object": "obj_npc_marker",
                      "x": 80, "y": 120},
        }}
        route = {
            "patch_id": "det_three_order",
            "rooms": {"hall": "room_ruins1", "garden": "room_ruins2"},
            "doors": {
                "zdoor": {"from": "hall", "to": "garden",
                          "x": 150, "y": 80, "spawn_x": 150, "spawn_y": 190},
                "adoor": {"from": "garden", "to": "hall",
                          "x": 90, "y": 80, "spawn_x": 100, "spawn_y": 190},
            },
        }
        lang = {
            "zh": {"zeta": {"prompt": "* 你好/%%"},
                   "alpha": {"prompt": "* 甲/%%"}},
            "en": {"zeta": {"prompt": "* Hi/%%"},
                   "alpha": {"prompt": "* Alpha/%%"}},
        }
        request = _req("build_from_three_inputs", roles=roles, route=route,
                       lang=lang)
        first = project.handle_request(copy.deepcopy(request))
        sorted_request = json.loads(json.dumps(
            request, sort_keys=True, ensure_ascii=False))
        second = project.handle_request(sorted_request)
        # 缺省主语言按语种代码字典序，不依赖输入映射键序
        self.assertEqual(first["primary_lang"], "en")
        self.assertEqual(second["primary_lang"], "en")
        self.assertEqual(first["defn_sha256"], second["defn_sha256"])
        self.assertEqual(first["snapshot_sha256"], second["snapshot_sha256"])
        # 映射输入的角色/门按 ID 字典序生成自动执行序
        order_lines = [line.strip() for line in
                       first["merged_defn_text"].splitlines()
                       if line.strip().startswith("- '")]
        self.assertEqual(order_lines[:4], [
            "- 'npc:alpha'", "- 'npc:zeta'",
            "- 'door:adoor'", "- 'door:zdoor'"])

    def test_build_from_template_inverse(self):
        files = _base_files()
        template = _call("extract_template", files=files)
        values = {item["name"]: item["original"]
                  for item in template["parameters"]}
        result = _call(
            "build_from_three_inputs",
            template_project_files=template["template_project_files"],
            template_parameters=template["parameters"],
            parameter_values=values)
        self.assertEqual(result["mode"], "template_inverse")
        self.assertEqual(result["defn_sha256"],
                         _call("merge", files=files)["defn_sha256"])
        changed_values = dict(values)
        changed_values["patch_id"] = "det_template_clone"
        changed_values["rooms.start.name"] = "room_ruins4"
        changed = _call(
            "build_from_three_inputs",
            template_project_files=template["template_project_files"],
            template_parameters=template["parameters"],
            parameter_values=changed_values)
        self.assertEqual(changed["patch_id"], "det_template_clone")
        self.assertIn("room_ruins4", changed["merged_defn_text"])

    def test_roundtrip_definition_project_and_single(self):
        files = _base_files()
        result = _call("roundtrip_definition", files=files)
        self.assertTrue(result["equivalent"])
        self.assertEqual(result["differences"], [])
        self.assertTrue(result["equivalent_to_source_project"])
        self.assertIn("chapters/roundtrip.yaml",
                      result["roundtrip_project_files"])
        merged = _call("merge", files=files)
        single = _call("roundtrip_definition",
                       single_defn_text=merged["merged_defn_text"])
        self.assertTrue(single["equivalent"])
        self.assertEqual(single["source_kind"], "defn")

    def test_unknown_op_and_malformed_request_rejected(self):
        with self.assertRaises(errors.ValidationError) as ctx:
            project.handle_request({"schema": project.REQUEST_SCHEMA,
                                    "module": "project",
                                    "op": "no_such_op"})
        self.assertIn("未知 op", str(ctx.exception))
        for request in (
            None,
            {},
            {"schema": "wrong", "module": "project", "op": "merge"},
            {"schema": project.REQUEST_SCHEMA, "module": "visual",
             "op": "merge"},
            {"schema": project.REQUEST_SCHEMA, "module": "project"},
            {"schema": project.REQUEST_SCHEMA, "module": "project",
             "op": 123},
        ):
            with self.assertRaises(errors.ValidationError):
                project.handle_request(request)
        with self.assertRaises(errors.ValidationError):
            _call("merge", files={"project.json": "{}"})

    def test_pure_deterministic_no_path_or_time_output(self):
        files = _base_files()
        request = _req("merge", files=files)
        first = project.handle_request(copy.deepcopy(request))
        second = project.handle_request(copy.deepcopy(request))
        self.assertEqual(project._canonical_json(first),
                         project._canonical_json(second))
        serialized = json.dumps(first, ensure_ascii=False)
        self.assertNotIn("/Users/", serialized)
        self.assertNotIn(str(REPO), serialized)
        for forbidden in ("timestamp", "generated_at", "created_at",
                          "nonce", "uuid"):
            self.assertNotIn(forbidden, serialized)
        # 请求对象不被原地修改
        self.assertEqual(request, _req("merge", files=files))
        # 显式 null 可选字段：manifest 传入 null 视作省略
        result = _call("merge", files=files, manifest=None)
        self.assertTrue(result["ok"])
        self.assertEqual(result["schema"], project.MERGE_SCHEMA)
        self.assertEqual(result["module"], "project")
        self.assertEqual(result["op"], "merge")

    def test_nonfinite_recursion_and_alias_conflicts_rejected(self):
        files = _base_files()
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("merge", files=files, manifest={"bad": float("inf")})
        self.assertIn("非有限", str(ctx.exception))
        with self.assertRaises(errors.ValidationError) as ctx:
            project.handle_request(_req(
                "merge", files=files, manifest={"bad": float("nan")}))
        self.assertIn("非有限", str(ctx.exception))
        nested = '"x"'
        for _ in range(1500):
            nested = "[" + nested + "]"
        deep_file = '{"schema":"deterline.author-project/v1","deep":' \
            + nested + "}"
        with self.assertRaises(errors.ValidationError):
            project.handle_request(_req(
                "merge", files={"project.json": deep_file}))
        merged = _call("merge", files=files)["merged_defn_text"]
        with self.assertRaises(errors.ValidationError) as ctx:
            _call("merge", files=files, single_defn_text=merged,
                  defn_text=merged)
        self.assertIn("歧义", str(ctx.exception))
        with self.assertRaises(errors.ValidationError):
            _call("roundtrip_definition", single_defn_text=merged,
                  defn_text=merged)


if __name__ == "__main__":
    unittest.main()
