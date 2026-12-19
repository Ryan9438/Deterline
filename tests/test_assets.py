"""D04 素材管理后端模块测试（全合成、进程内、无磁盘写/网络/外部进程）。

覆盖：目录与路径安全、PNG 解析/尺寸/透明度、替换与引用更新、缺源与路径移动
诊断、按章节导出依赖树/分享件/哈希对账、未引用清单、子工程命名空间、版本差
分与变更包独立验证、基线核对、审批分流局部版本、模板影响与迁移候选、章/语
种隔离子集、本地包重建 fail-closed、批量替换预览/apply、未知 op/非法请求拒绝、
确定性与无本机路径。
"""

import base64
import copy
import json
import struct
import sys
import unittest
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from deterline import assets, errors  # noqa: E402


def _chunk(ctype, data):
    return (struct.pack(">I", len(data)) + ctype + data
            + struct.pack(">I", zlib.crc32(ctype + data) & 0xffffffff))


def _png(width, height, color_type=6, bit_depth=8, trns=False,
         bad_crc=False, truncate=False):
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    row = b"\x00" + bytes([0x40]) * (width * channels)
    raw = row * height
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    chunks = [_chunk(b"IHDR", ihdr)]
    if trns:
        payload = b"\x00\x01" if color_type == 0 else b"\x00\x01\x00\x02\x00\x03"
        if color_type == 3:
            payload = b"\x00\x00"
        chunks.append(_chunk(b"tRNS", payload))
    chunks.append(_chunk(b"IDAT", zlib.compress(raw)))
    chunks.append(_chunk(b"IEND", b""))
    if bad_crc:
        ctype, data = b"IHDR", ihdr
        chunks[0] = (struct.pack(">I", len(data)) + ctype + data
                     + struct.pack(">I", (zlib.crc32(ctype + data) + 1)
                                   & 0xffffffff))
    data = b"\x89PNG\r\n\x1a\n" + b"".join(chunks)
    if truncate:
        data = data[:14]
    return data


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _asset(aid="spr_hero", name="Hero", kind="sprite", file="hero.png",
           license_="CC-BY-4.0", purpose="主角", resource_id="res_hero",
           **extra):
    out = {
        "id": aid, "name": name, "kind": kind, "file": file,
        "license": license_, "purpose": purpose, "resource_id": resource_id,
    }
    out.update(extra)
    return out


def _catalog(*items):
    return {"assets": list(items)}


def _req(op, **params):
    request = {
        "schema": assets.AUTHOR_REQUEST_SCHEMA,
        "module": "assets",
        "op": op,
    }
    request.update(params)
    return assets.handle_request(request)


PNG_HERO = _png(2, 3, 6)
PNG_SIDE = _png(1, 2, 0)
PNG_BG = _png(4, 2, 2)
PNG_A = _png(2, 2, 6)
PNG_A2 = _png(3, 2, 6)
PNG_B = _png(2, 2, 4)
PNG_C = _png(1, 1, 0)
PNG_D = _png(2, 2, 2)
PNG_ALT = _png(4, 3, 6)
PNG_FACE = _png(2, 3, 6)

ASSET_HERO = _asset(width=2, height=3, mime="image/png")
CAT_HERO = _catalog(ASSET_HERO)
FILES_HERO = {"hero.png": _b64(PNG_HERO)}


class TestCatalogValidate(unittest.TestCase):
    def test_validate_canonical_sort_and_digest(self):
        b = _asset(aid="bg_room", name="Room BG", kind="background",
                   file="bg.png", resource_id="res_bg")
        result = _req("catalog_validate",
                      catalog=_catalog(ASSET_HERO, b))
        self.assertTrue(result["ok"])
        self.assertEqual(result["module"], "assets")
        self.assertEqual(result["op"], "catalog_validate")
        self.assertEqual(result["schema"], assets.CATALOG_SCHEMA)
        self.assertEqual(result["count"], 2)
        self.assertEqual([a["id"] for a in result["assets"]],
                         ["bg_room", "spr_hero"])
        self.assertEqual(result["catalog"]["schema"], assets.CATALOG_SCHEMA)
        self.assertEqual(result["catalog_sha256"], result["digest"])
        self.assertEqual(len(result["catalog_sha256"]), 64)
        self.assertEqual(result["catalog_sha256"],
                         assets.compute_catalog_sha256(
                             _catalog(ASSET_HERO, b)))
        again = _req("catalog_validate", catalog=_catalog(ASSET_HERO, b))
        self.assertEqual(result, again)

    def test_validate_rejects_duplicate_unknown_missing_and_unsafe(self):
        bad_cases = [
            _catalog(ASSET_HERO, dict(ASSET_HERO)),
            _catalog(dict(ASSET_HERO, unknown_field="x")),
        ]
        for field in ("license", "purpose", "resource_id"):
            missing = dict(ASSET_HERO)
            missing.pop(field)
            bad_cases.append(_catalog(missing))
        for path in ("../evil.png", "/abs/x.png", "sub/x.png", "a\\b.png",
                     "bad\x01.png", "~home.png", "bad:name.png"):
            bad_cases.append(_catalog(dict(ASSET_HERO, file=path)))
        bad_cases.extend([
            _catalog(dict(ASSET_HERO, kind="sound")),
            _catalog({**{k: v for k, v in ASSET_HERO.items()
                         if k != "height"}, "width": 2}),
            _catalog(dict(ASSET_HERO, data_base64="!!!notbase64")),
            _catalog(dict(ASSET_HERO, refs="nope")),
            {"assets": "not-a-list"},
        ])
        for bad in bad_cases:
            with self.subTest(bad=bad):
                with self.assertRaises(errors.ValidationError) as ctx:
                    _req("catalog_validate", catalog=bad)
                message = str(ctx.exception)
                self.assertIn("assets.", message)
                self.assertNotIn("/Users", message)

    def test_validate_data_base64_and_optional_fields(self):
        asset = _asset(data_base64=_b64(PNG_HERO), width=2, height=3,
                       refs=["res_other", {"node": "n1"}])
        result = _req("catalog_validate", assets=[asset])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["assets"][0]["data_base64"], _b64(PNG_HERO))
        self.assertEqual(len(result["assets"][0]["refs"]), 2)

    def test_params_container_supported(self):
        request = {
            "schema": assets.AUTHOR_REQUEST_SCHEMA,
            "module": "assets",
            "op": "catalog_validate",
            "params": {"catalog": CAT_HERO},
        }
        result = assets.handle_request(request)
        self.assertEqual(result["catalog_sha256"],
                         _req("catalog_validate", catalog=CAT_HERO)[
                             "catalog_sha256"])


class TestPngCheck(unittest.TestCase):
    def test_png_dimensions_alpha_and_color_types(self):
        result = _req("png_check", items=[
            {"asset_id": "spr_hero", "file": "hero.png",
             "mime": "image/png", "expected_width": 2,
             "expected_height": 3, "expected_alpha": True},
            {"asset_id": "spr_side", "file": "side.png",
             "expected_width": 1, "expected_height": 2,
             "require_alpha": False, "forbid_alpha": True},
            {"asset_id": "spr_gray_alpha", "file": "gray.png",
             "expected_alpha": True},
        ], files={
            "hero.png": _b64(PNG_HERO),
            "side.png": _b64(PNG_SIDE),
            "gray.png": _b64(_png(1, 2, 0, trns=True)),
        })
        self.assertEqual(result["schema"], assets.PNG_CHECK_SCHEMA)
        self.assertTrue(result["valid"])
        self.assertEqual(result["checked"], 3)
        by_file = {it["file"]: it for it in result["items"]}
        hero = by_file["hero.png"]
        self.assertEqual((hero["width"], hero["height"], hero["bit_depth"],
                          hero["color_type"], hero["has_alpha"]),
                         (2, 3, 8, 6, True))
        self.assertEqual(hero["errors"], [])
        side = by_file["side.png"]
        self.assertFalse(side["has_alpha"])
        self.assertEqual(side["color_type"], 0)
        self.assertTrue(by_file["gray.png"]["has_alpha"])

    def test_non_png_size_name_mime_and_parse_errors(self):
        result = _req("png_check", items=[
            {"asset_id": "a", "file": "not.png", "data_base64": _b64(b"nope")},
            {"asset_id": "b", "file": "wrong.jpg", "mime": "image/jpeg",
             "data_base64": _b64(PNG_HERO)},
            {"asset_id": "c", "file": "size.png", "expected_width": 9,
             "data_base64": _b64(PNG_HERO)},
            {"asset_id": "d", "file": "gray.png", "require_alpha": True,
             "data_base64": _b64(PNG_SIDE)},
            {"asset_id": "e", "file": "missing.png"},
            {"asset_id": "f", "file": "crc.png",
             "data_base64": _b64(_png(1, 1, 6, bad_crc=True))},
            {"asset_id": "g", "file": "trunc.png",
             "data_base64": _b64(_png(1, 1, 6, truncate=True))},
        ], files={})
        self.assertFalse(result["valid"])
        by_id = {it["asset_id"]: it for it in result["items"]}
        self.assertIn("not_png", by_id["a"]["errors"])
        self.assertIsNone(by_id["a"]["width"])
        self.assertIn("filename_not_png", by_id["b"]["errors"])
        self.assertIn("mime_mismatch", by_id["b"]["errors"])
        self.assertIn("width_mismatch", by_id["c"]["errors"])
        self.assertIn("alpha_missing", by_id["d"]["errors"])
        self.assertIn("file_missing", by_id["e"]["errors"])
        self.assertIn("bad_crc", by_id["f"]["errors"])
        self.assertTrue(by_id["g"]["errors"])
        self.assertTrue(all("ok" in it and "errors" in it
                            for it in result["items"]))

    def test_png_check_catalog_mode_and_unsafe_name_redaction(self):
        result = _req("png_check", catalog=CAT_HERO, files=FILES_HERO)
        self.assertTrue(result["valid"])
        self.assertEqual(result["items"][0]["asset_id"], "spr_hero")
        self.assertEqual(result["items"][0]["width"], 2)
        unsafe = _req("png_check", items=[
            {"asset_id": "x", "file": "/Users/private/hero.png",
             "data_base64": _b64(PNG_HERO)},
        ])
        self.assertIn("unsafe_file_path", unsafe["items"][0]["errors"])
        self.assertNotIn("/Users", json.dumps(unsafe, ensure_ascii=False))
        self.assertEqual(unsafe["items"][0]["file"], "hero.png")

    def test_png_check_files_only_mode(self):
        result = _req("png_check", files=FILES_HERO)
        self.assertTrue(result["valid"])
        self.assertEqual(result["checked"], 1)


class TestReplacementAndRefUpdate(unittest.TestCase):
    def setUp(self):
        self.asset_alt = _asset(aid="spr_alt", name="Alt", file="alt.png",
                                resource_id="res_old", width=1, height=2)
        self.catalog = _catalog(ASSET_HERO, self.asset_alt)
        self.new_png = _png(3, 4, 6)
        self.files = {
            "hero.png": _b64(PNG_HERO),
            "hero_new.png": _b64(self.new_png),
            "alt.png": _b64(PNG_SIDE),
        }
        self.refs = [
            {"chapter": "ch1", "node": "n1", "field": "sprite",
             "asset_id": "spr_hero"},
            {"chapter": "ch1", "node": "n2", "field": "sprite",
             "asset_id": "res_old"},
        ]

    def test_replacement_preview_affected_nodes_and_hashes(self):
        request = {
            "schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
            "op": "replacement_preview", "catalog": self.catalog,
            "files": self.files, "refs": self.refs,
            "replacements": {
                "spr_hero": {
                    "file": "hero_new.png", "width": 3, "height": 4,
                    "sha256": assets._sha256_bytes(self.new_png),
                },
                "spr_alt": {"resource_id": "res_new"},
            },
        }
        before_input = copy.deepcopy(request)
        result = assets.handle_request(request)
        self.assertEqual(request, before_input)
        self.assertEqual(result["schema"], assets.REPLACEMENT_SCHEMA)
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["writes"], [])
        nodes = {(n["node"], n["field"], n["asset_id"])
                 for n in result["affected_nodes"]}
        self.assertIn(("n1", "sprite", "spr_hero"), nodes)
        self.assertIn(("n2", "sprite", "spr_alt"), nodes)
        by_asset = {a["asset_id"]: a for a in result["assets"]}
        hero = by_asset["spr_hero"]
        self.assertEqual(hero["before"]["width"], 2)
        self.assertEqual(hero["after"]["width"], 3)
        self.assertEqual(hero["after"]["height"], 4)
        self.assertEqual(hero["before"]["sha256"],
                         assets._sha256_bytes(PNG_HERO))
        self.assertEqual(hero["after"]["sha256"],
                         assets._sha256_bytes(self.new_png))
        self.assertIn("file", hero["changed_fields"])
        self.assertIn("sha256", hero["changed_fields"])
        alt_updates = [u for u in result["ref_updates"]
                       if u["asset_id"] == "spr_alt"]
        self.assertEqual(alt_updates[0]["old_reference"], "res_old")
        self.assertEqual(alt_updates[0]["new_reference"], "res_new")
        self.assertEqual(result["summary"]["affected_nodes"], 2)

    def test_replacement_ref_update_and_defn_text(self):
        defn = ("chapter ch1\nnode n1\nsprite = spr_hero\n"
                "chapter ch2 node n2 sprite = spr_hero\n")
        result = _req("ref_update", catalog=self.catalog, files=self.files,
                      defn=defn,
                      replacements={"spr_hero": {"width": 5, "height": 6,
                                                 "sha256": "a" * 64}})
        self.assertEqual(result["schema"], assets.REF_UPDATE_SCHEMA)
        self.assertTrue(result["dry_run"])
        nodes = {(n["chapter"], n["node"], n["field"])
                 for n in result["affected_nodes"]}
        self.assertIn(("ch1", "n1", "sprite"), nodes)
        self.assertIn(("ch2", "n2", "sprite"), nodes)
        self.assertEqual(result["ref_updates"][0]["new_reference"],
                         "spr_hero")
        self.assertTrue(any(r["asset_id"] == "spr_hero"
                            for r in result["updated_refs"]))

    def test_replacement_rejects_unknown_conflict_and_unsafe(self):
        with self.assertRaises(errors.ValidationError):
            _req("replacement_preview", catalog=self.catalog,
                 refs=self.refs, replacements={"unknown": {"width": 1,
                                                           "height": 1}})
        with self.assertRaises(errors.ValidationError):
            _req("replacement_preview", catalog=self.catalog,
                 refs=self.refs,
                 replacements=[
                     {"asset_id": "spr_hero", "width": 1, "height": 1},
                     {"asset_id": "spr_hero", "width": 2, "height": 2},
                 ])
        with self.assertRaises(errors.ValidationError):
            _req("replacement_preview", catalog=self.catalog,
                 files=self.files, refs=self.refs,
                 replacements={"spr_hero": {"file": "hero_new.png",
                                            "sha256": "b" * 64}})
        with self.assertRaises(errors.ValidationError):
            _req("replacement_preview", catalog=self.catalog,
                 refs=self.refs,
                 replacements={"spr_hero": {"file": "../escape.png"}})


class TestMissingSource(unittest.TestCase):
    def test_path_moved_basename_candidate_no_silent_repair(self):
        result = _req("missing_source", catalog=CAT_HERO,
                      available_files=["images/hero.png"])
        codes = [d["code"] for d in result["diagnostics"]]
        self.assertIn("path_moved", codes)
        self.assertFalse(result["auto_repaired"])
        self.assertEqual(result["repairs"], [])
        self.assertEqual(result["remap_candidates"][0]["candidate_file"],
                         "images/hero.png")
        self.assertEqual(result["remap_candidates"][0]["basename"],
                         "hero.png")
        self.assertTrue(result["summary"]["has_path_moves"])

    def test_missing_catalog_file_not_in_manifest_and_missing_resource(self):
        result = _req("missing_source", catalog=CAT_HERO,
                      available_files=["other.png", "extra.png"],
                      manifest=["other.png"],
                      refs=[{"chapter": "ch1", "node": "n1",
                             "field": "sprite",
                             "asset_id": "res_missng"}])
        codes = [d["code"] for d in result["diagnostics"]]
        self.assertIn("missing_catalog_file", codes)
        self.assertIn("not_in_manifest", codes)
        self.assertIn("missing_resource", codes)
        diagnostics = {d["code"]: d for d in result["diagnostics"]}
        self.assertEqual(diagnostics["not_in_manifest"]["file"], "extra.png")
        self.assertTrue(diagnostics["missing_resource"]["suggestions"])

    def test_missing_tool_distinguished(self):
        result = _req("missing_source", catalog=CAT_HERO,
                      refs=[{"node": "n1", "field": "sprite",
                             "asset_id": "res_hero"}],
                      tool_available=False)
        codes = [d["code"] for d in result["diagnostics"]]
        self.assertIn("missing_tool", codes)
        self.assertNotIn("missing_catalog_file", codes)
        self.assertEqual(result["tool_status"]["status"], "missing")
        self.assertFalse(result["auto_repaired"])
        result2 = _req("missing_source", catalog=CAT_HERO,
                       available_files=["hero.png"],
                       tools={"utmt": False, "extractor": True})
        self.assertEqual(result2["tool_status"]["missing_tools"], ["utmt"])
        self.assertIn("missing_tool",
                      [d["code"] for d in result2["diagnostics"]])

    def test_manifest_ok_and_resource_id_ref_ok(self):
        result = _req("missing_source", catalog=CAT_HERO,
                      available_files=["hero.png"], manifest=["hero.png"],
                      refs=[{"node": "n1", "field": "sprite",
                             "asset_id": "res_hero"}])
        self.assertEqual(result["diagnostics"], [])
        self.assertFalse(result["summary"]["has_missing_resource"])


class TestExportUsedAndUnused(unittest.TestCase):
    def setUp(self):
        self.catalog = _catalog(
            _asset(aid="spr_hero", file="hero.png", width=2, height=3,
                   mime="image/png"),
            _asset(aid="spr_side", file="side.png", width=1, height=2),
            _asset(aid="spr_rare", file="rare.png", width=2, height=2),
            _asset(aid="bg_room", kind="background", file="bg.png",
                   resource_id="res_bg", width=4, height=2),
        )
        self.files = {"hero.png": _b64(PNG_HERO), "side.png": _b64(PNG_SIDE),
                      "bg.png": _b64(PNG_BG)}
        self.chapters = {"ch1": ["n1", "n3"], "ch2": ["n2"],
                         "ch3": ["n4"]}
        self.refs = [
            {"chapter": "ch1", "node": "n1", "field": "sprite",
             "asset_id": "spr_hero"},
            {"chapter": "ch1", "node": "n3", "field": "background",
             "asset_id": "bg_room"},
            {"chapter": "ch2", "node": "n2", "field": "sprite",
             "asset_id": "spr_hero"},
            {"chapter": "ch3", "node": "n4", "field": "sprite",
             "asset_id": "spr_rare"},
        ]

    def test_export_tree_shared_package_and_reconciliation(self):
        result = _req("export_used", catalog=self.catalog, files=self.files,
                      selected_chapters=["ch1", "ch2"],
                      chapters=self.chapters, refs=self.refs)
        self.assertEqual(result["schema"], assets.EXPORT_USED_SCHEMA)
        self.assertEqual(result["selected_chapters"], ["ch1", "ch2"])
        tree = {c["chapter"]: c for c in result["dependency_tree"]}
        self.assertEqual(sorted(tree), ["ch1", "ch2"])
        ch1_nodes = {n["node"]: n["asset_ids"] for n in tree["ch1"]["nodes"]}
        self.assertEqual(ch1_nodes["n1"], ["spr_hero"])
        self.assertEqual(ch1_nodes["n3"], ["bg_room"])
        self.assertEqual(result["shared"], ["spr_hero"])
        self.assertEqual(result["included_assets"],
                         ["bg_room", "spr_hero"])
        self.assertIn("spr_rare", result["excluded_assets"])
        self.assertIn("spr_side", result["excluded_assets"])
        self.assertEqual(result["missing"], [])
        self.assertEqual(sorted(result["package_files"]),
                         ["bg.png", "hero.png"])
        self.assertEqual(base64.b64decode(result["package_files"]["hero.png"]),
                         PNG_HERO)
        self.assertTrue(result["reconciliation_ok"])
        self.assertTrue(result["package_matches_dependency_tree"])
        for entry in result["hash_reconciliation"]:
            self.assertTrue(entry["match"])
            self.assertEqual(entry["source_sha256"],
                             entry["packaged_sha256"])
        single = _req("export_used", catalog=self.catalog, files=self.files,
                      selected_chapters=["ch1"], chapters=self.chapters,
                      refs=self.refs)
        self.assertEqual(single["shared"], [])
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("/Users", serialized)
        self.assertNotIn(str(REPO), serialized)

    def test_export_missing_dependency_and_hash_mismatch(self):
        refs = self.refs + [
            {"chapter": "ch3", "node": "n4", "field": "overlay",
             "asset_id": "spr_missing"},
        ]
        result = _req("export_used", catalog=self.catalog, files=self.files,
                      selected_chapters=["ch3"], chapters=self.chapters,
                      refs=refs)
        reasons = sorted(m["reason"] for m in result["missing_details"])
        self.assertEqual(reasons, ["asset_not_in_catalog", "file_missing"])
        self.assertEqual(result["missing"], ["spr_missing", "spr_rare"])
        self.assertEqual(result["required_assets"], ["spr_rare"])
        self.assertEqual(result["included_assets"], [])
        self.assertFalse(result["package_matches_dependency_tree"])
        self.assertFalse(result["reconciliation_ok"])
        self.assertEqual(result["hash_reconciliation"],
                         result["reconciliation"])
        mismatch = _req(
            "export_used", catalog=self.catalog, files=self.files,
            selected_chapters=["ch1"], chapters=self.chapters,
            refs=self.refs,
            expected_hashes={"spr_hero": "0" * 64})
        self.assertFalse(mismatch["reconciliation_ok"])
        self.assertFalse(mismatch["package_matches_dependency_tree"])
        hero_rec = [r for r in mismatch["hash_reconciliation"]
                    if r["asset_id"] == "spr_hero"][0]
        self.assertFalse(hero_rec["match"])
        self.assertEqual(hero_rec["status"], "hash_mismatch")

    def test_unused_list_read_only_candidates(self):
        refs = [{"chapter": "ch1", "node": "n1", "field": "sprite",
                 "asset_id": "spr_hero"},
                {"chapter": "ch1", "node": "n1", "field": "sprite",
                 "asset_id": "bg_rom"}]
        result = _req("unused_list", catalog=self.catalog, refs=refs)
        self.assertEqual(result["schema"], assets.UNUSED_SCHEMA)
        self.assertTrue(result["read_only"])
        self.assertEqual(result["removed"], [])
        ids = [u["asset_id"] for u in result["unused"]]
        self.assertNotIn("spr_hero", ids)
        self.assertIn("bg_room", ids)
        bg = [u for u in result["unused"] if u["asset_id"] == "bg_room"][0]
        self.assertEqual(bg["file"], "bg.png")
        self.assertEqual(bg["reason"], "no_references")
        self.assertTrue(bg["candidates"])
        self.assertEqual(result["used_assets"], ["spr_hero"])


class TestSubprojectScope(unittest.TestCase):
    def setUp(self):
        self.catalog = _catalog(
            ASSET_HERO,
            _asset(aid="spr_side", file="side.png", resource_id="res_side"),
        )

    def test_prefix_rename_import_scope_and_conflicts(self):
        refs = [{"chapter": "ch1", "node": "n1", "field": "sprite",
                 "asset_id": "spr_hero"}]
        result = _req("subproject_scope", catalog=self.catalog,
                      refs=refs, subproject={"id": "sub"},
                      asset_ids=["spr_hero"], prefix="sub_")
        self.assertEqual(result["schema"], assets.SUBPROJECT_SCOPE_SCHEMA)
        self.assertTrue(result["can_import"])
        self.assertEqual(result["renamed_ids"],
                         {"spr_hero": "sub_spr_hero"})
        self.assertEqual(result["import_scope"]["asset_ids"],
                         ["sub_spr_hero"])
        self.assertEqual(result["ref_updates"][0]["new_asset_id"],
                         "sub_spr_hero")
        self.assertEqual(result["import_scope"]["refs"][0]["asset_id"],
                         "sub_spr_hero")
        existing = _catalog(
            _asset(aid="sub_spr_hero", file="other.png",
                   resource_id="res_other"))
        conflict = _req("subproject_scope", catalog=self.catalog,
                        refs=refs, asset_ids=["spr_hero"],
                        prefix="sub_", existing_catalog=existing)
        self.assertFalse(conflict["can_import"])
        self.assertIn("namespace_conflict",
                      [c["code"] for c in conflict["conflicts"]])

    def test_closure_namespace_and_file_or_unknown_conflicts(self):
        refs = [{"chapter": "ch1", "node": "n1", "field": "sprite",
                 "asset_id": "spr_hero"},
                {"chapter": "ch1", "node": "n2", "field": "sprite",
                 "asset_id": "spr_side"}]
        result = _req("subproject_scope", catalog=self.catalog,
                      refs=refs, subproject={"id": "demo", "nodes": ["n1"]})
        self.assertEqual(result["namespace"], "demo__")
        self.assertEqual(result["renamed_ids"],
                         {"spr_hero": "demo__spr_hero"})
        self.assertEqual(sorted(result["import_scope"]["asset_ids"]),
                         ["demo__spr_hero"])
        target = _catalog(
            _asset(aid="other", file="hero.png", resource_id="res_other"))
        file_conflict = _req("subproject_scope", catalog=self.catalog,
                             asset_ids=["spr_hero"], prefix="sub_",
                             existing_catalog=target)
        self.assertIn("file_conflict",
                      [c["code"] for c in file_conflict["conflicts"]])
        unknown = _req("subproject_scope", catalog=self.catalog,
                       asset_ids=["nope", "spr_hero", "spr_hero"],
                       prefix="sub_")
        codes = [c["code"] for c in unknown["conflicts"]]
        self.assertIn("unknown_asset", codes)
        self.assertIn("duplicate_asset", codes)
        self.assertFalse(unknown["can_import"])


class TestDiffAndChangePackage(unittest.TestCase):
    def setUp(self):
        self.old = {
            "version": "v1",
            "catalog": _catalog(
                _asset(aid="a", name="A", file="a.png", resource_id="res_a",
                       width=2, height=2),
                _asset(aid="b", name="B", file="b.png", resource_id="res_b",
                       width=2, height=2),
                _asset(aid="c", name="C", file="c.png", resource_id="res_c",
                       width=1, height=1),
            ),
            "files": {"a.png": _b64(PNG_A), "b.png": _b64(PNG_B),
                      "c.png": _b64(PNG_C)},
            "refs": [
                {"chapter": "ch1", "node": "n1", "field": "sprite",
                 "asset_id": "a"},
                {"chapter": "ch1", "node": "n2", "field": "sprite",
                 "asset_id": "b"},
            ],
        }
        self.new = {
            "version": "v2",
            "catalog": _catalog(
                _asset(aid="a", name="A", file="a.png", resource_id="res_a",
                       width=3, height=2),
                _asset(aid="b2", name="B", file="b.png", resource_id="res_b",
                       width=2, height=2),
                _asset(aid="d", name="D", file="d.png", resource_id="res_d",
                       width=2, height=2),
            ),
            "files": {"a.png": _b64(PNG_A2), "b.png": _b64(PNG_B),
                      "d.png": _b64(PNG_D)},
            "refs": [
                {"chapter": "ch1", "node": "n1", "field": "sprite",
                 "asset_id": "a"},
                {"chapter": "ch1", "node": "n2", "field": "sprite",
                 "asset_id": "b2"},
            ],
        }

    def test_diff_assets_renamed_replaced_summary_and_hash(self):
        result = _req("diff_assets", old=self.old, new=self.new)
        self.assertEqual(result["schema"], assets.DIFF_SCHEMA)
        self.assertEqual(result["old_version"]["version"], "v1")
        self.assertEqual(result["new_version"]["version"], "v2")
        self.assertEqual([x["asset_id"] for x in result["added"]], ["d"])
        self.assertEqual([x["asset_id"] for x in result["deleted"]], ["c"])
        self.assertEqual([x["asset_id"] for x in result["replaced"]], ["a"])
        self.assertIn("width", result["replaced"][0]["changed_fields"])
        self.assertIn("content_sha256", result["replaced"][0]["changed_fields"])
        self.assertEqual(len(result["renamed"]), 1)
        self.assertEqual(result["renamed"][0]["old_id"], "b")
        self.assertEqual(result["renamed"][0]["new_id"], "b2")
        self.assertEqual(result["renamed"][0]["match_by"], "resource_id")
        self.assertEqual(result["file_diff"]["changed"][0]["file"], "a.png")
        self.assertEqual(result["ref_diff"]["updated"][0]["old_asset_id"], "b")
        self.assertEqual(result["ref_diff"]["updated"][0]["new_asset_id"], "b2")
        self.assertEqual(result["summary"]["added"], 1)
        self.assertEqual(result["summary"]["deleted"], 1)
        self.assertEqual(result["summary"]["replaced"], 1)
        self.assertEqual(result["summary"]["renamed"], 1)
        package = result["change_package"]
        self.assertEqual(package["schema"], assets.CHANGE_PACKAGE_SCHEMA)
        self.assertEqual(package["package_sha256"], result["package_sha256"])
        verified = assets.verify_change_package(package)
        self.assertTrue(verified["valid"])
        self.assertEqual(verified["errors"], [])

    def test_change_package_build_verify_and_tamper(self):
        built = _req("change_package", mode="build", old=self.old,
                     new=self.new)
        self.assertEqual(built["schema"], assets.CHANGE_PACKAGE_SCHEMA)
        self.assertTrue(built["valid"])
        package = built["package"]
        verified = _req("change_package", mode="verify", package=package)
        self.assertTrue(verified["valid"])
        self.assertEqual(verified["package_sha256_actual"],
                         package["package_sha256"])
        tampered = copy.deepcopy(package)
        tampered["summary"]["added"] = 99
        bad = assets.verify_change_package(tampered)
        self.assertFalse(bad["valid"])
        self.assertTrue(bad["errors"])
        bad_op = _req("change_package", mode="verify", package=tampered)
        self.assertFalse(bad_op["valid"])
        wrong_schema = copy.deepcopy(package)
        wrong_schema["schema"] = "deterline.other/v1"
        self.assertFalse(assets.verify_change_package(wrong_schema)["valid"])
        self.assertFalse(assets.verify_change_package([])["valid"])

    def test_compare_versions_preserves_both_identities(self):
        result = _req("compare_versions", old=self.old, new=self.new)
        self.assertEqual(result["schema"], assets.COMPARE_VERSIONS_SCHEMA)
        self.assertEqual(result["old"]["version"], "v1")
        self.assertEqual(result["new"]["version"], "v2")
        self.assertEqual(result["versions"]["old"]["version"], "v1")
        self.assertEqual(result["versions"]["new"]["version"], "v2")
        self.assertFalse(result["same_content"])
        self.assertFalse(result["identical"])
        same_bundle_old = {"version": "v1", "catalog": CAT_HERO,
                           "files": FILES_HERO}
        same_bundle_new = {"version": "v2", "catalog": CAT_HERO,
                           "files": FILES_HERO}
        same = _req("compare_versions", old=same_bundle_old,
                    new=same_bundle_new)
        self.assertTrue(same["same_content"])
        self.assertFalse(same["same_version_label"])
        self.assertFalse(same["identical"])
        self.assertEqual(same["old"]["version"], "v1")
        self.assertEqual(same["new"]["version"], "v2")

    def test_flat_old_new_catalog_form_and_determinism(self):
        result = _req("diff_assets",
                      old_catalog=self.old["catalog"],
                      new_catalog=self.new["catalog"],
                      old_files=self.old["files"], new_files=self.new["files"])
        self.assertEqual(result["old_version"]["version"], None)
        self.assertEqual(result["summary"]["added"], 1)
        again = _req("diff_assets",
                     old_catalog=self.old["catalog"],
                     new_catalog=self.new["catalog"],
                     old_files=self.old["files"], new_files=self.new["files"])
        self.assertEqual(result, again)


class TestImportBaseline(unittest.TestCase):
    def setUp(self):
        self.bundle = {"version": "v1", "catalog": CAT_HERO,
                       "files": FILES_HERO}
        self.sha = assets.compute_baseline_sha256(self.bundle)

    def test_accepts_matching_base_sha_and_version(self):
        result = _req("import_baseline", base_sha256=self.sha,
                      expected_version="v1", current=self.bundle)
        self.assertEqual(result["schema"], assets.IMPORT_BASELINE_SCHEMA)
        self.assertTrue(result["accepted"])
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["base_sha256_matches"])
        self.assertTrue(result["version_matches"])
        self.assertFalse(result["needs_rebuild"])
        self.assertFalse(result["manual_choice_required"])
        self.assertEqual(result["actual"]["base_sha256"],
                         self.sha)

    def test_wrong_baseline_explains_rebuild_or_manual_choice(self):
        result = _req("import_baseline", base_sha256="0" * 64,
                      expected_version="v1", current=self.bundle)
        self.assertFalse(result["accepted"])
        self.assertEqual(result["status"], "baseline_mismatch")
        self.assertTrue(result["needs_rebuild"])
        self.assertTrue(result["manual_choice_required"])
        self.assertTrue(result["recommendations"])
        self.assertIn("rebuild_on_correct_baseline",
                      result["suggested_actions"])
        self.assertIn("manual_merge", result["suggested_actions"])
        wrong_version = _req("import_baseline", base_sha256=self.sha,
                             expected_version="v2", current=self.bundle)
        self.assertFalse(wrong_version["accepted"])
        self.assertEqual(wrong_version["status"], "version_mismatch")
        self.assertFalse(wrong_version["version_matches"])
        with self.assertRaises(errors.ValidationError):
            _req("import_baseline", base_sha256="xyz", current=self.bundle)
        with self.assertRaises(errors.ValidationError):
            _req("import_baseline", expected_version="v1")


class TestApprovalMarks(unittest.TestCase):
    def test_approved_pending_split_and_partial_version(self):
        base = {"version": "v1", "catalog": CAT_HERO, "files": FILES_HERO,
                "refs": [{"chapter": "ch1", "node": "n1",
                          "field": "sprite", "asset_id": "spr_hero"}]}
        new_asset = _asset(aid="spr_new", file="new.png", name="New",
                           resource_id="res_new", width=1, height=1)
        replaced = dict(ASSET_HERO, width=9, height=9)
        changes = [
            {"id": "c1", "kind": "asset", "action": "add",
             "asset": new_asset},
            {"id": "c2", "kind": "asset", "action": "replace",
             "asset_id": "spr_hero", "asset": replaced},
            {"id": "c3", "kind": "ref", "action": "update",
             "node": "n1", "field": "sprite",
             "old_asset_id": "spr_hero", "new_asset_id": "spr_new"},
        ]
        request = {
            "schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
            "op": "approval_marks", "base": base, "changes": changes,
            "approval_marks": {"c1": True, "c2": False, "c3": "approved"},
        }
        original = copy.deepcopy(request)
        result = assets.handle_request(request)
        self.assertEqual(request, original)
        self.assertEqual(result["schema"], assets.APPROVAL_MARKS_SCHEMA)
        self.assertEqual(result["approved"], ["c1", "c3"])
        self.assertEqual(result["pending"], ["c2"])
        self.assertEqual(result["marks"],
                         {"c1": "approved", "c2": "pending",
                          "c3": "approved"})
        self.assertEqual(len(result["approved_changes"]), 2)
        self.assertEqual(len(result["pending_changes"]), 1)
        partial = result["current_partial_version"]
        ids = [a["id"] for a in partial["catalog"]]
        self.assertEqual(ids, ["spr_hero", "spr_new"])
        hero = [a for a in partial["catalog"] if a["id"] == "spr_hero"][0]
        self.assertEqual((hero["width"], hero["height"]), (2, 3))
        self.assertEqual(partial["refs"][0]["asset_id"], "spr_new")
        self.assertEqual(partial["ref_updates"][0]["change_id"], "c3")
        self.assertEqual(result["conflicts"], [])
        self.assertTrue(partial["version"].startswith("v1+partial-"))
        self.assertEqual(partial["files_sha256"],
                         assets._sha256_canonical(
                             {"hero.png": assets._sha256_bytes(PNG_HERO)}))

    def test_conflicting_marks_rejected(self):
        changes = [{"id": "c1", "kind": "asset", "action": "add",
                    "asset": _asset(aid="spr_x", file="x.png",
                                    resource_id="res_x"),
                    "approved": False}]
        with self.assertRaises(errors.ValidationError):
            _req("approval_marks", changes=changes,
                 approval_marks={"c1": True})
        with self.assertRaises(errors.ValidationError):
            _req("approval_marks", changes=[
                {"id": "c1", "kind": "asset", "action": "add",
                 "asset": _asset(aid="spr_x", file="x.png",
                                 resource_id="res_x")}],
                 approval_marks={"c1": "unknown"})


class TestTemplateImpact(unittest.TestCase):
    def test_template_impact_dimensions_license_refs_and_candidates(self):
        catalog = _catalog(
            ASSET_HERO,
            _asset(aid="spr_alt", file="alt.png", resource_id="res_alt",
                   license_="CC-BY-4.0", width=4, height=3),
            _asset(aid="spr_face", file="face.png", resource_id="res_face",
                   license_="CC-BY-4.0", width=2, height=3),
            _asset(aid="spr_legacy", file="legacy.png",
                   resource_id="res_legacy", license_="CC-BY-4.0",
                   width=2, height=2),
        )
        files = {"hero.png": _b64(PNG_HERO), "alt.png": _b64(PNG_ALT),
                 "face.png": _b64(PNG_FACE)}
        refs = [{"chapter": "ch1", "node": "n1", "field": "sprite",
                 "asset_id": "spr_hero"}]
        old_t = {"version": "t1", "slots": [
            {"slot": "hero", "kind": "sprite", "width": 2, "height": 3,
             "license": "CC-BY-4.0", "resource_id": "res_hero"},
            {"slot": "face", "kind": "sprite", "width": 2, "height": 3,
             "license": "CC-BY-4.0", "resource_id": "res_face_old"},
            {"slot": "legacy", "width": 2, "height": 2,
             "resource_id": "res_legacy"},
        ]}
        new_t = {"version": "t2", "slots": [
            {"slot": "hero", "kind": "sprite", "width": 4, "height": 3,
             "license": "CC-BY-4.0", "resource_id": "res_hero"},
            {"slot": "face", "kind": "sprite", "width": 2, "height": 3,
             "license": "MIT", "resource_id": "res_face"},
            {"slot": "missing", "width": 8, "height": 8,
             "resource_id": "res_missing"},
        ]}
        result = _req("template_impact", old_template=old_t,
                      new_template=new_t, catalog=catalog, files=files,
                      refs=refs)
        self.assertEqual(result["schema"], assets.TEMPLATE_IMPACT_SCHEMA)
        codes = {i["code"] for i in result["impacts"]}
        self.assertIn("dimension_mismatch", codes)
        self.assertIn("license_incompatible", codes)
        self.assertIn("slot_removed", codes)
        self.assertIn("slot_changed", codes)
        self.assertIn("resource_mapping_changed", codes)
        self.assertIn("missing_asset", codes)
        self.assertTrue(result["summary"]["blocking"])
        self.assertTrue(result["summary"]["requires_migration"])
        dim = [i for i in result["impacts"]
               if i["code"] == "dimension_mismatch"][0]
        self.assertEqual(dim["asset_id"], "spr_hero")
        self.assertEqual(dim["before"]["width"], 2)
        self.assertEqual(dim["after"]["width"], 4)
        self.assertTrue(any(r["node"] == "n1"
                            for r in result["affected_refs"]))
        hero_candidates = [c for c in result["migration_candidates"]
                           if c["slot"] == "hero"][0]
        self.assertIn("spr_alt", hero_candidates["candidates"])
        removed = [i for i in result["impacts"]
                   if i["code"] == "slot_removed"]
        self.assertTrue(any(i["slot"] == "legacy" for i in removed))
        self.assertEqual(result["old_version"], "t1")
        self.assertEqual(result["new_version"], "t2")


class TestChapterLanguageImport(unittest.TestCase):
    def setUp(self):
        self.catalog = _catalog(
            _asset(aid="a", file="a.png", resource_id="res_a",
                   width=2, height=2),
            _asset(aid="b", file="b.png", resource_id="res_b",
                   width=2, height=2),
            _asset(aid="c", file="c.png", resource_id="res_c",
                   width=2, height=2),
        )
        self.files = {"a.png": _b64(PNG_A), "b.png": _b64(PNG_B),
                      "c.png": _b64(PNG_C)}
        self.chapters = {"ch1": ["n1", "n2"], "ch2": ["n3"]}
        self.refs = [
            {"chapter": "ch1", "node": "n1", "field": "sprite",
             "asset_id": "a"},
            {"chapter": "ch1", "node": "n2", "field": "sprite",
             "asset_id": "b"},
            {"chapter": "ch2", "node": "n3", "field": "sprite",
             "asset_id": "c"},
        ]
        self.asset_languages = {"a": "zh", "b": "en", "c": ["zh", "en"]}

    def test_chapter_and_language_isolated_subsets(self):
        result = _req("chapter_language_import", catalog=self.catalog,
                      files=self.files, chapters=self.chapters,
                      refs=self.refs, selected_chapters=["ch1"],
                      selected_languages=["zh"],
                      asset_languages=self.asset_languages)
        self.assertEqual(result["schema"], assets.CHAPTER_LANGUAGE_SCHEMA)
        self.assertTrue(result["rehearsal_only"])
        self.assertEqual(result["subset"]["asset_ids"], ["a"])
        self.assertEqual(result["comparison"]["included_assets"], ["a"])
        self.assertIn("b", result["comparison"]["excluded_assets"])
        self.assertIn("c", result["comparison"]["excluded_assets"])
        self.assertEqual(result["missing"], [])
        self.assertEqual(base64.b64decode(result["subset"]["files"]["a.png"]),
                         PNG_A)
        en = _req("chapter_language_import", catalog=self.catalog,
                  files=self.files, chapters=self.chapters, refs=self.refs,
                  selected_chapters=["ch1"], selected_languages=["en"],
                  asset_languages=self.asset_languages)
        self.assertEqual(en["subset"]["asset_ids"], ["b"])
        lang_only = _req("chapter_language_import", catalog=self.catalog,
                         files=self.files, chapters=self.chapters,
                         refs=self.refs, selected_languages=["zh"],
                         asset_languages=self.asset_languages)
        self.assertEqual(lang_only["subset"]["asset_ids"], ["a", "c"])
        self.assertIn("ch1", lang_only["selected_chapters"])
        self.assertIn("ch2", lang_only["selected_chapters"])

    def test_ref_language_missing_dependency_and_validation(self):
        catalog = _catalog(_asset(aid="b", file="b.png", resource_id="res_b"))
        result = _req("chapter_language_import", catalog=catalog,
                      files={}, chapters=self.chapters, refs=self.refs,
                      selected_chapters=["ch1"], selected_languages=["zh"],
                      asset_languages={"a": "zh", "b": "en"})
        reasons = [m["reason"] for m in result["missing"]]
        self.assertIn("asset_not_in_catalog", reasons)
        missing = _req("chapter_language_import", catalog=self.catalog,
                       files={}, chapters=self.chapters, refs=self.refs,
                       selected_chapters=["ch1"],
                       selected_languages=["zh"],
                       asset_languages=self.asset_languages)
        self.assertIn("file_missing",
                      [m["reason"] for m in missing["missing"]])
        ref_lang = _req("chapter_language_import", catalog=self.catalog,
                        files=self.files, chapters=self.chapters,
                        refs=[{"chapter": "ch1", "node": "n1",
                               "field": "sprite", "asset_id": "a",
                               "language": "zh"}],
                        selected_chapters=["ch1"],
                        selected_languages=["zh"])
        self.assertEqual(ref_lang["subset"]["asset_ids"], ["a"])
        with self.assertRaises(errors.ValidationError):
            _req("chapter_language_import", catalog=self.catalog,
                 files=self.files, chapters=self.chapters, refs=self.refs,
                 selected_chapters=["unknown"],
                 selected_languages=["zh"],
                 asset_languages=self.asset_languages)
        with self.assertRaises(errors.ValidationError):
            _req("chapter_language_import", catalog=self.catalog,
                 files=self.files, chapters=self.chapters, refs=self.refs)


class TestRebuildPackage(unittest.TestCase):
    def setUp(self):
        self.catalog = _catalog(
            _asset(aid="spr_hero", file="hero.png", width=2, height=3,
                   mime="image/png"),
            _asset(aid="notes", kind="background", file="notes.txt",
                   resource_id="res_notes", license_="CC0",
                   purpose="说明"),
        )
        self.notes = "原创素材说明\n"
        self.files = {
            "hero.png": _b64(PNG_HERO),
            "notes.txt": {"text": self.notes},
        }
        self.hashes = {
            "spr_hero": assets._sha256_bytes(PNG_HERO),
            "notes.txt": assets._sha256_bytes(self.notes.encode("utf-8")),
        }

    def test_rebuild_success_base64_text_and_reconciliation(self):
        request = {
            "schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
            "op": "rebuild_package",
            "package": {"catalog": self.catalog, "files": self.files,
                        "hashes": self.hashes},
        }
        clone = copy.deepcopy(request)
        result = assets.handle_request(request)
        self.assertEqual(request, clone)
        self.assertEqual(result["schema"], assets.REBUILD_SCHEMA)
        self.assertTrue(result["rebuilt"])
        self.assertFalse(result["fail_closed"])
        self.assertTrue(result["hashes_ok"])
        self.assertTrue(result["dimensions_ok"])
        self.assertEqual(base64.b64decode(result["rebuilt_files"]["hero.png"]),
                         PNG_HERO)
        self.assertEqual(result["rebuilt_text_files"]["notes.txt"],
                         self.notes)
        self.assertEqual(result["file_meta"]["hero.png"]["sha256"],
                         self.hashes["spr_hero"])
        self.assertEqual([r["status"] for r in result["reconciliation"]],
                         ["ok", "ok"])
        self.assertEqual(result["diagnostics"], [])

    def test_rebuild_missing_source_and_missing_tool_fail_closed(self):
        pkg = {"catalog": self.catalog,
               "files": {"hero.png": _b64(PNG_HERO)}}
        missing = _req("rebuild_package", package=pkg)
        self.assertFalse(missing["rebuilt"])
        self.assertTrue(missing["fail_closed"])
        self.assertEqual(missing["rebuilt_files"], {})
        self.assertEqual(missing["rebuilt_text_files"], {})
        self.assertIn("missing_source",
                      [d["code"] for d in missing["diagnostics"]])
        self.assertEqual(missing["missing"][0]["asset_id"], "notes")
        tool = _req("rebuild_package", package=pkg, tool_available=False)
        self.assertFalse(tool["rebuilt"])
        self.assertIn("missing_tool",
                      [d["code"] for d in tool["diagnostics"]])
        self.assertEqual(tool["tool_status"]["status"], "missing")

    def test_rebuild_unsafe_path_hash_dimension_and_bad_png(self):
        unsafe_catalog = _catalog(
            _asset(aid="bad", file="../evil.png", resource_id="res_bad"))
        unsafe = _req("rebuild_package", package={
            "catalog": unsafe_catalog,
            "files": {"evil.png": _b64(PNG_HERO)}})
        self.assertFalse(unsafe["rebuilt"])
        self.assertTrue(unsafe["fail_closed"])
        self.assertIn("unsafe_path",
                      [d["code"] for d in unsafe["diagnostics"]])
        self.assertEqual(unsafe["rebuilt_files"], {})
        serialized = json.dumps(unsafe, ensure_ascii=False)
        self.assertNotIn("/Users", serialized)
        self.assertNotIn("..", serialized)
        bad_hash = _req("rebuild_package", package={
            "catalog": _catalog(_asset(aid="spr_hero", file="hero.png")),
            "files": {"hero.png": _b64(PNG_HERO)},
            "hashes": {"spr_hero": "0" * 64}})
        self.assertFalse(bad_hash["rebuilt"])
        self.assertFalse(bad_hash["hashes_ok"])
        self.assertIn("hash_mismatch",
                      [d["code"] for d in bad_hash["diagnostics"]])
        bad_dims = _req("rebuild_package", package={
            "catalog": _catalog(_asset(aid="spr_hero", file="hero.png",
                                       width=9, height=9)),
            "files": {"hero.png": _b64(PNG_HERO)}})
        self.assertFalse(bad_dims["rebuilt"])
        self.assertIn("dimension_mismatch",
                      [d["code"] for d in bad_dims["diagnostics"]])
        bad_png = _req("rebuild_package", package={
            "catalog": _catalog(_asset(aid="bad", file="bad.png",
                                       resource_id="res_bad")),
            "files": {"bad.png": _b64(b"not a png")}})
        self.assertFalse(bad_png["rebuilt"])
        self.assertIn("invalid_png",
                      [d["code"] for d in bad_png["diagnostics"]])


class TestBatchReplace(unittest.TestCase):
    def setUp(self):
        self.refs = [{"chapter": "ch1", "node": "n1", "field": "sprite",
                      "asset_id": "spr_hero"}]
        self.text = ("sprite=spr_hero sprite2=spr_hero_extra\n"
                     "other=spr_bg\n")
        self.files = {
            "room_table.txt": {"text": self.text},
            "image.png": _b64(PNG_HERO),
        }
        self.replacements = {"spr_hero": "spr_new", "spr_bg": "spr_bg2"}

    def test_preview_locations_no_mutation_and_boundaries(self):
        request = {
            "schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
            "op": "batch_replace", "refs": self.refs,
            "files": self.files, "replacements": self.replacements,
        }
        clone = copy.deepcopy(request)
        result = assets.handle_request(request)
        self.assertEqual(request, clone)
        self.assertEqual(result["schema"], assets.BATCH_REPLACE_SCHEMA)
        self.assertFalse(result["applied"])
        self.assertTrue(result["dry_run"])
        self.assertNotIn("new_files", result)
        file_entries = [p for p in result["preview"] if p["source"] == "file"]
        self.assertEqual(len(file_entries), 2)
        self.assertEqual([(p["file"], p["line"]) for p in file_entries],
                         [("room_table.txt", 1), ("room_table.txt", 2)])
        olds = [p["old"] for p in file_entries]
        self.assertEqual(olds, ["spr_hero", "spr_bg"])
        self.assertNotIn("spr_hero_extra", olds)
        ref_entries = [p for p in result["preview"] if p["source"] == "ref"]
        self.assertEqual(len(ref_entries), 1)
        self.assertEqual((ref_entries[0]["node"], ref_entries[0]["field"]),
                         ("n1", "sprite"))
        self.assertEqual(ref_entries[0]["new"], "spr_new")

    def test_apply_returns_new_files_without_mutating_input(self):
        request = {
            "schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
            "op": "batch_replace", "refs": self.refs,
            "files": self.files, "replacements": self.replacements,
            "apply": True,
        }
        clone = copy.deepcopy(request)
        result = assets.handle_request(request)
        self.assertEqual(request, clone)
        self.assertTrue(result["applied"])
        self.assertFalse(result["dry_run"])
        new_text = base64.b64decode(
            result["new_files"]["room_table.txt"]).decode("utf-8")
        self.assertEqual(
            new_text,
            "sprite=spr_new sprite2=spr_hero_extra\nother=spr_bg2\n")
        self.assertEqual(base64.b64decode(result["new_files"]["image.png"]),
                         PNG_HERO)
        self.assertEqual(len(result["changed_files"]), 1)
        self.assertEqual(result["changed_files"][0]["file"], "room_table.txt")
        self.assertEqual(result["updated_refs"][0]["asset_id"], "spr_new")
        self.assertEqual(result["unmatched_replacements"], [])

    def test_list_replacements_unmatched_and_conflict(self):
        result = _req("batch_replace", files=self.files,
                      replacements=[{"old": "spr_hero", "new": "spr_x"},
                                    {"old": "none", "new": "spr_y"}])
        self.assertEqual(result["unmatched_replacements"], ["none"])
        self.assertIn("spr_hero",
                      [p["old"] for p in result["preview"]])
        with self.assertRaises(errors.ValidationError):
            _req("batch_replace", files=self.files,
                 replacements=[{"old": "spr_hero", "new": "spr_x"},
                               {"old": "spr_hero", "new": "spr_y"}])


    def test_batch_replace_strict_bool_mode_and_conflicts(self):
        base = dict(files=self.files, replacements=self.replacements)
        for kwargs in (
                {"apply": "false"},
                {"apply": 1},
                {"dry_run": "false"},
                {"dry_run": 0},
                {"mode": "apply_all"},
                {"mode": 123},
                {"apply": True, "dry_run": True},
                {"mode": "apply", "dry_run": True},
                {"mode": "preview", "apply": True},
                {"mode": "preview", "dry_run": False}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(errors.ValidationError):
                    _req("batch_replace", **base, **kwargs)
        preview = _req("batch_replace", **base, dry_run=True)
        self.assertFalse(preview["applied"])
        applied = _req("batch_replace", **base, mode="apply")
        self.assertTrue(applied["applied"])
        self.assertFalse(applied["dry_run"])


class TestDispatchDeterminismAndSafety(unittest.TestCase):
    def test_schema_constants_and_request_rejection(self):
        self.assertEqual(assets.AUTHOR_REQUEST_SCHEMA,
                         "deterline.author-request/v1")
        self.assertEqual(assets.CATALOG_SCHEMA,
                         "deterline.asset-catalog/v1")
        self.assertEqual(assets.CHANGE_PACKAGE_SCHEMA,
                         "deterline.asset-change-package/v1")
        bad_requests = [
            [],
            {"schema": "wrong", "module": "assets", "op": "catalog_validate"},
            {"schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "other",
             "op": "catalog_validate"},
            {"schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets"},
            {"schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
             "op": "does_not_exist"},
            {"schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
             "op": "catalog_validate", "catalog": CAT_HERO,
             "params": {"catalog": CAT_HERO}},
        ]
        for req in bad_requests:
            with self.subTest(req=req):
                with self.assertRaises(errors.ValidationError) as ctx:
                    assets.handle_request(req)
                message = str(ctx.exception)
                self.assertIn("assets.", message)
                self.assertNotIn("/Users", message)
        with self.assertRaises(errors.ValidationError):
            assets.handle_request({
                "schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
                "op": "unknown_op_xyz"})
        try:
            assets.handle_request({
                "schema": assets.AUTHOR_REQUEST_SCHEMA, "module": "assets",
                "op": "unknown_op_xyz"})
        except errors.ValidationError as exc:
            self.assertIn("未知操作", str(exc))

    def test_read_files_pure_helper_encodings_and_rejections(self):
        decoded = assets.read_files({
            "a.png": "base64:" + _b64(PNG_HERO),
            "b.txt": {"hex": b"hi".hex()},
            "c.txt": {"text": "你好"},
            "d.bin": bytes(b"raw"),
            "e.txt": "hex:6869",
        })
        self.assertEqual(decoded["a.png"], PNG_HERO)
        self.assertEqual(decoded["b.txt"], b"hi")
        self.assertEqual(decoded["c.txt"], "你好".encode("utf-8"))
        self.assertEqual(decoded["d.bin"], b"raw")
        self.assertEqual(decoded["e.txt"], b"hi")
        with self.assertRaises(errors.ValidationError):
            assets.read_files({"../escape.png": _b64(PNG_HERO)})
        with self.assertRaises(errors.ValidationError):
            assets.read_files({"hero.png": "!!!badbase64"})

    def test_nonfinite_recursion_and_canonical_rejections(self):
        bad_catalog = copy.deepcopy(CAT_HERO)
        bad_catalog["assets"][0]["refs"] = [float("inf")]
        with self.assertRaises(errors.ValidationError) as ctx:
            assets.handle_request(_req("catalog_validate",
                                       catalog=bad_catalog))
        self.assertIn("非有限", str(ctx.exception))
        with self.assertRaises(errors.ValidationError) as ctx:
            assets.handle_request(_req(
                "catalog_validate",
                catalog={"assets": [{"refs": [float("nan")]}]}))
        self.assertIn("非有限", str(ctx.exception))
        with self.assertRaises(errors.ValidationError) as ctx:
            assets._canonical_json({"x": float("inf")})
        self.assertIn("可规范化", str(ctx.exception))
        deep = {"leaf": "x"}
        for _ in range(1500):
            deep = {"n": deep}
        with self.assertRaises(errors.ValidationError):
            assets.handle_request(_req("catalog_validate",
                                       catalog={"deep": deep}))
        # 1e999 JSON 解析后在 router 与直接入口均被有限值守卫拒绝
        with self.assertRaises(errors.ValidationError) as ctx:
            assets.handle_request(_req("catalog_validate",
                                       catalog={"assets": [{"w": 1e999}]}))
        self.assertIn("非有限", str(ctx.exception))

    def test_all_ops_deterministic_and_no_local_paths_or_timestamps(self):
        old = {"version": "v1", "catalog": CAT_HERO, "files": FILES_HERO}
        new_bundle = {
            "version": "v2",
            "catalog": _catalog(dict(ASSET_HERO, width=3)),
            "files": {"hero.png": _b64(_png(3, 3, 6))},
        }
        responses = [
            _req("catalog_validate", catalog=CAT_HERO),
            _req("png_check", catalog=CAT_HERO, files=FILES_HERO),
            _req("export_used", catalog=CAT_HERO, files=FILES_HERO,
                 selected_chapters=["ch1"], chapters={"ch1": ["n1"]},
                 refs=[{"chapter": "ch1", "node": "n1",
                        "field": "sprite", "asset_id": "spr_hero"}]),
            _req("diff_assets", old=old, new=new_bundle),
            _req("import_baseline",
                 base_sha256=assets.compute_baseline_sha256(old),
                 current=old),
            _req("rebuild_package", package={"catalog": CAT_HERO,
                                             "files": FILES_HERO}),
            _req("batch_replace", files=FILES_HERO,
                 replacements={"spr_hero": "spr_x"}),
        ]
        for response in responses:
            self.assertTrue(response["ok"])
            self.assertEqual(response["module"], "assets")
            self.assertIn("schema", response)
            first = json.dumps(response, sort_keys=True, ensure_ascii=False)
            self.assertNotIn("/Users", first)
            self.assertNotIn(str(REPO), first)
            self.assertNotIn("Steam", first)
            self.assertNotIn("game.ios", first)
            self.assertNotIn("timestamp", first)
            self.assertNotIn("created_at", first)
        catalog_again = _req("catalog_validate", catalog=CAT_HERO)
        self.assertEqual(catalog_again, responses[0])
        diff_again = _req("diff_assets", old=old, new=new_bundle)
        self.assertEqual(diff_again, responses[3])
        self.assertEqual(
            json.dumps(responses[2], sort_keys=True, ensure_ascii=False),
            json.dumps(_req(
                "export_used", catalog=CAT_HERO, files=FILES_HERO,
                selected_chapters=["ch1"], chapters={"ch1": ["n1"]},
                refs=[{"chapter": "ch1", "node": "n1",
                       "field": "sprite", "asset_id": "spr_hero"}]),
                sort_keys=True, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
