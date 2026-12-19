"""Command adapters and the registry used by CLI dispatch and documentation."""

import sys
import tempfile
from pathlib import Path

from . import config, file0, inifile, paths, sandbox, state, transactions, utmt
from .cmds import cjk, code, dialogue, doctor, door, npc, recovery, room, save_cmds, sprite, verify, visual, workbench
from .cmds import authoring as cmds_authoring
from .storyline import commands as storyline


def _storyline_plan_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("storyline-plan 需要 --value (定义 YAML 路径)")
    rc = storyline.cmd_storyline_plan(game_file, args.value, json_out=args.json)
    if rc:
        sys.exit(rc)   # R13 P1-1：CLI 层退出码保真（拒绝≠成功）


def _storyline_geometry_data_win(args, parser, game_file):
    # 17 号 B01：只读可走性诊断（门/NPC 是否落在可达地面）
    if args.value is None:
        parser.error("storyline-geometry 需要 --value (定义 YAML 路径)")
    rc = storyline.cmd_storyline_geometry(
        game_file, args.value, json_out=args.json)
    if rc:
        sys.exit(rc)


def _storyline_contract_any(args, parser, target):
    # 17 号 A03：作者合同自描述（纯函数，无 UTMT/无游戏）
    rc = storyline.cmd_storyline_contract(json_out=args.json)
    if rc:
        sys.exit(rc)


def _storyline_build_any(args, parser, target):
    # any 路由（对齐 recovery 执行入口）：自解析游戏文件 + 自管 game_edit
    # 上下文——产物指纹/O7 差异必须在上下文**退出**（批量提交落盘）之后读取，
    # data_win 包装内读到的永远是提交前的基线副本（C4 实测教训）
    if args.value is None:
        parser.error("storyline-build 需要 --value (定义 YAML 路径)")
    if not args.workspace:
        parser.error("storyline-build 需要 --workspace (构建工作区名)")
    rc = storyline.cmd_storyline_build(
        paths.resolve_game_data_file(args.dir), args.value, args.workspace,
        json_out=args.json,
        flag_write=bool(getattr(args, "flag_write", False)),
        view_track=bool(getattr(args, "view_track", False)),
        value2=getattr(args, "value2", None))
    if rc:
        sys.exit(rc)


def _storyline_undo_any(args, parser, target):
    # 包 25：前态撤销入口（应用回执 + 指纹匹配备份；写前全裁决）
    if args.value is None:
        parser.error("storyline-undo 需要 --value (定义 YAML 路径)")
    rc = storyline.cmd_storyline_undo(
        paths.resolve_game_data_file(args.dir), args.value,
        json_out=args.json, value2=getattr(args, "value2", None))
    if rc:
        sys.exit(rc)


def _storyline_apply_any(args, parser, target):
    # any 路由（对齐 recovery 执行入口）：自解析游戏文件（无回退），
    # 整包应用直走事务层（EditPlan + journal），不经工作区编辑包装
    if args.value is None:
        parser.error("storyline-apply 需要 --value (定义 YAML 路径)")
    if not args.workspace:
        parser.error("storyline-apply 需要 --workspace (构建工作区名)")
    if args.commit and args.preview:
        # R5 P2-3 同款（prune-purge 先例）：--preview 语义 = 零动作，不得被
        # --commit 覆盖——此前 storyline-apply --preview --commit 会真写目标
        parser.error("storyline-apply 的 --commit 与 --preview 互斥（预览=零动作）")
    rc = storyline.cmd_storyline_apply(
        None, paths.resolve_game_data_file(args.dir), args.value,
        args.workspace, commit=bool(args.commit), json_out=args.json,
        value2=getattr(args, "value2", None))
    if rc:
        sys.exit(rc)


def _storyline_start_any(args, parser, target):
    # 包 31：作者起步路由（只读；fatal 缺失 exit 1）
    rc = storyline.cmd_storyline_start(args.dir, json_out=args.json)
    if rc:
        sys.exit(rc)


def _storyline_pack_any(args, parser, target):
    # 包 30：可重建包（stdout JSON——原创定义 + 元数据；零游戏数据）
    if args.value is None or args.value2 is None:
        parser.error("storyline-pack 需要 --value 与 --value2（两份定义）")
    rc = storyline.cmd_storyline_pack(
        paths.resolve_game_data_file(args.dir), args.value, args.value2)
    if rc:
        sys.exit(rc)


def _workbench_any(args, parser, target):
    # 17 号 D02：本地作者工作台（仅 127.0.0.1；不调用 UTMT/不启动游戏）
    rc = workbench.cmd_workbench(args.value, port=args.port)
    if rc:
        sys.exit(rc)


def _visual_any(args, parser, target):
    # 17 号 D03：可视推演（纯 JSON，只读；不调用 UTMT/不启动游戏）
    rc = visual.cmd_visual(
        args.value, value2=getattr(args, "value2", None),
        json_out=bool(getattr(args, "json", False)))
    if rc:
        sys.exit(rc)


def _authoring_any(args, parser, target):
    # 17 号 D04：创作流转（纯 JSON 请求路由；只读不写盘；不调用 UTMT/游戏）
    rc = cmds_authoring.cmd_authoring(
        args.value, json_out=bool(getattr(args, "json", False)))
    if rc:
        sys.exit(rc)


def _storyline_compose_any(args, parser, target):
    # 包 26/27：组合预览（只读）——所有权冲突表 + 合成计划
    if args.value is None or args.value2 is None:
        parser.error("storyline-compose 需要 --value 与 --value2（两份定义）")
    rc = storyline.cmd_storyline_compose(
        paths.resolve_game_data_file(args.dir), args.value, args.value2,
        json_out=args.json)
    if rc:
        sys.exit(rc)


def _backup_index(args, parser, target):
    save_dir = None
    save_dir_error = None
    try:
        save_dir = paths.find_save_dir(args.dir)
    except FileNotFoundError as exc:
        # B P2-2：--json 模式 stderr 必须静默，原因并入 payload warnings
        # （与 _recovery_scan/_doctor 同型）；人读模式由 cmd 内 warnings
        # 循环打印到 stderr
        save_dir_error = str(exc)
    code = save_cmds.cmd_backup_index(
        save_dir, args.dir,
        with_hash=bool(getattr(args, "hash", False)),
        json_out=bool(getattr(args, "json", False)),
        save_dir_error=save_dir_error)
    if code:
        sys.exit(code)  # 两侧定位均失败 = 2（可区分空索引与路径错误）


def _backup_prune(args, parser, target):
    save_dir = None
    save_dir_error = None
    try:
        save_dir = paths.find_save_dir(args.dir)
    except FileNotFoundError as exc:
        # B P2-2：--json 模式 stderr 必须静默，原因并入 payload warnings
        save_dir_error = str(exc)
    raw = getattr(args, "keep_archives", 3)
    keep_archives = 3 if raw is None else int(raw)
    if keep_archives < 1:
        parser.error(f"--keep-archives 必须 ≥ 1（收到 {keep_archives}）")
    if bool(getattr(args, "commit", False)) and state.PREVIEW:
        parser.error("--preview 与 --commit 互斥（R5 P2-3：执行动词不接受预览门）")
    code = save_cmds.cmd_backup_prune(
        save_dir, args.dir, keep_archives=keep_archives,
        json_out=bool(getattr(args, "json", False)),
        save_dir_error=save_dir_error,
        commit=bool(getattr(args, "commit", False)))
    if code:
        sys.exit(code)  # 2 = 两侧定位均失败；1 = commit 拒绝/移动失败


def _prune_purge(args, parser, target):
    # 06 §4：purge 真删除（backup-prune --commit 移入批次的永久清理入口）。
    # 默认预览；--commit 真删除（不可逆）；--preview × --commit 互斥（R5 P2-3）。
    json_out = bool(getattr(args, "json", False))
    if bool(getattr(args, "commit", False)) and state.PREVIEW:
        parser.error("--preview 与 --commit 互斥（执行动词不接受预览门）")
    try:
        save_dir = paths.find_save_dir(args.dir)
    except FileNotFoundError as exc:
        if not json_out:
            print(f"（存档目录未定位：{exc}）", file=sys.stderr)
        save_dir = None
    code = save_cmds.cmd_prune_purge(
        save_dir, args.dir, commit=bool(getattr(args, "commit", False)),
        json_out=json_out)
    if code:
        sys.exit(code)  # 1 = 存在拒绝批次（manifest 缺失/损坏）；2 = 定位失败


def _recovery_scan(args, parser, target):
    # --dir 语义与 backup-index 一致：文件/目录均接受，游戏侧用
    # resolve_game_data_file（recovery 内部调用），存档侧 find_save_dir。
    json_out = bool(getattr(args, "json", False))
    try:
        save_dir = paths.find_save_dir(args.dir)
    except FileNotFoundError as exc:
        # --json 模式警告进 JSON warnings（stdout 纯度），不进 stderr（B P3-1）
        if not json_out:
            print(f"（存档目录未定位：{exc}）", file=sys.stderr)
        save_dir = None
    code = recovery.cmd_recovery_scan(save_dir, args.dir, json_out=json_out)
    if code:
        sys.exit(code)  # 1 = 发现未完结运行记录/孤儿暂存；2 = 两侧定位均失败


def _recovery_apply(args, parser, target):
    # 06 §4 执行入口：默认预览零动作；--commit + --direction 择向执行。
    json_out = bool(getattr(args, "json", False))
    try:
        save_dir = paths.find_save_dir(args.dir)
    except FileNotFoundError as exc:
        if not json_out:
            print(f"（存档目录未定位：{exc}）", file=sys.stderr)
        save_dir = None
    direction = getattr(args, "direction", None)
    commit = bool(getattr(args, "commit", False))
    if commit and direction not in ("rollback", "complete"):
        parser.error("--commit 需要 --direction rollback|complete")
    if commit and state.PREVIEW:
        parser.error("--preview 与 --commit 互斥（R5 P2-3：执行动词不接受预览门）")
    code = recovery.cmd_recovery_apply(
        save_dir, args.dir, direction=direction, commit=commit,
        json_out=json_out)
    if code:
        sys.exit(code)  # 1 = 拒绝（混合/外部改动/副本缺失/多记录）；2 = 定位失败


def _recovery_clean(args, parser, target):
    # 06 §4 执行入口：现场重分类；默认预览，--commit 清理可清项。
    json_out = bool(getattr(args, "json", False))
    if bool(getattr(args, "commit", False)) and state.PREVIEW:
        parser.error("--preview 与 --commit 互斥（R5 P2-3：执行动词不接受预览门）")
    try:
        save_dir = paths.find_save_dir(args.dir)
    except FileNotFoundError as exc:
        if not json_out:
            print(f"（存档目录未定位：{exc}）", file=sys.stderr)
        save_dir = None
    code = recovery.cmd_recovery_clean(
        save_dir, args.dir, commit=bool(getattr(args, "commit", False)),
        json_out=json_out)
    if code:
        sys.exit(code)  # 1 = 存在拒绝项（指引已打印）；2 = 定位失败


def _doctor(args, parser, target):
    json_out = bool(getattr(args, "json", False))
    save_dir_error = None
    try:
        save_dir = paths.find_save_dir(args.dir)
    except FileNotFoundError as exc:
        if not json_out:
            # 人读：仅此处打印（doctor 项 detail 保持原样空——避免横幅前后双句）
            print(f"  ✗ 存档目录定位 — {exc}", file=sys.stderr)
        else:
            save_dir_error = str(exc)  # JSON：原因进 items[0].detail（B P2）
        save_dir = None
    doctor.cmd_doctor(save_dir, args.dir, json_out=json_out,
                      save_dir_error=save_dir_error)


def _md5(args, parser, target):
    save_cmds.cmd_md5(paths.resolve_game_data_file(args.dir))


def _sandbox_restore(args, parser, target):
    save_cmds.cmd_sandbox_restore(paths.resolve_game_data_file(args.dir))


def _set_derived(args, parser, target):
    if args.key is None or args.value is None:
        parser.error("set-derived 需要 --key (HP/MAXHP/AT/DF) 和 --value")
    code.cmd_set_derived(paths.find_save_dir(args.dir), paths.find_game_data_file(args.dir),
                         args.key, args.value)


def _list_strings_data_win(args, parser, game_file):
    dialogue.cmd_strg_list(game_file, args.limit, args.offset, args.hex)


def _get_string_data_win(args, parser, game_file):
    if args.key is None:
        parser.error("--key 是必需的 (字符串索引)")
    dialogue.cmd_strg_get(game_file, int(args.key))


def _set_string_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key 和 --value 是必需的")
    dialogue.cmd_strg_set(game_file, int(args.key), args.value)


def _add_string_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (新对话文本)")
    dialogue.cmd_strg_add(game_file, args.value)


def _delete_string_data_win(args, parser, game_file):
    if args.key is None:
        parser.error("--key 是必需的 (要删除的索引)")
    dialogue.cmd_strg_delete(game_file, int(args.key))


def _replace_string_data_win(args, parser, game_file):
    if args.old is None or args.value is None:
        parser.error("--old 和 --value 是必需的")
    dialogue.cmd_strg_replace(game_file, args.old, args.value)


def _search_strings_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (搜索关键词)")
    dialogue.cmd_strg_search(game_file, args.value, args.limit)


def _list_codes_data_win(args, parser, game_file):
    code.cmd_code_list(game_file, args.limit, args.offset)


def _decompile_code_data_win(args, parser, game_file):
    if args.key is None:
        parser.error("--key 是必需的 (代码名称)")
    code.cmd_code_decompile(game_file, args.key, args.limit, search=args.search or args.old or "")


def _replace_code_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key 和 --value 是必需的 (代码名称 + GML 源码或文件路径)")
    code.cmd_code_replace(game_file, args.key, args.value, value_is_file=args.file_path,
                     show_diff=args.show_diff, dry_run=args.dry_run)


def _find_replace_code_data_win(args, parser, game_file):
    if args.key is None or args.old is None or args.value is None:
        parser.error("--key, --old 和 --value 是必需的")
    code.cmd_code_find_replace(game_file, args.key, args.old, args.value,
                          show_diff=args.show_diff, dry_run=args.dry_run)


def _search_textdata_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (搜索关键词)")
    dialogue.cmd_textdata_search(game_file, args.value, args.limit)


def _add_textentry_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key 和 --value 是必需的")
    dialogue.cmd_textdata_add(game_file, args.key, args.value,
                     face=args.face, emotion=args.emotion)


def _guided_add_dialogue_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key (文本 key) 和 --value (对话内容) 是必需的")
    dialogue.cmd_guided_add_dialogue(game_file, args.key, args.value,
                            face=args.face, emotion=args.emotion)


def _delete_textentry_data_win(args, parser, game_file):
    if args.key is None:
        parser.error("--key 是必需的 (要删除的 textdata key)")
    dialogue.cmd_textdata_delete(game_file, args.key)


def _update_textentry_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key 和 --value 是必需的 (已存在的 textdata key + 新文本)")
    dialogue.cmd_textdata_update(game_file, args.key, args.value,
                        face=args.face, emotion=args.emotion)


def _search_vars_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (变量名/精灵名/任意代码片段)")
    code.cmd_search_vars(game_file, args.value, args.limit)


def _room_objects_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间内部名，如 torielroom)")
    room.cmd_room_objects(game_file, args.value)


def _create_script_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key 和 --value 是必需的 (代码名 + GML 源码或文件路径)")
    code.cmd_create_script(game_file, args.key, args.value, value_is_file=args.file_path)


def _search_sctext_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (搜索关键词)")
    dialogue.cmd_search_sctext(game_file, args.value, args.limit)


def _spawn_obj_data_win(args, parser, game_file):
    if args.value is None or args.key is None:
        parser.error("--value (房间名) 和 --key (对象名) 是必需的")
    room.cmd_spawn_obj(game_file, args.value, args.key, args.x, args.y)


def _npc_dialogue_data_win(args, parser, game_file):
    if args.value is None or args.key is None:
        parser.error("--value (房间名) 和 --key (对象名) 是必需的")
    if args.text_key is None or args.text is None:
        parser.error("--text-key (textdata key) 和 --text (对话内容) 是必需的")
    npc.cmd_npc_dialogue(game_file, args.value, args.key, args.x, args.y,
                     args.text_key, args.text,
                     face=args.face, emotion=args.emotion, once=args.once,
                     range_=args.range)


def _npc_choice_data_win(args, parser, game_file):
    if args.value is None or args.key is None:
        parser.error("--value (房间名) 和 --key (对象名) 是必需的")
    if args.text_key is None or args.text is None:
        parser.error("--text-key (选择文本 key) 和 --text (选择文本) 是必需的")
    # I1（R21 P2 实机窗口教训）：--typer 必须透传——cjk_w3 实机修正链经本通道
    # 构建，typer 被静默丢弃回 5，r3ok.ios 全文 typer=5（字体栈在而 typer 31
    # 不在）。None → 5（默认路径零变行为）；显式值原样转发（31 = CJK 组合）。
    typer = 5 if args.typer is None else args.typer
    npc.cmd_npc_choice(game_file, args.value, args.key, args.x, args.y,
                   args.text_key, args.text,
                   yes_key=args.yes_text_key, yes_text=args.yes_text,
                   no_key=args.no_text_key, no_text=args.no_text,
                   face=args.face, emotion=args.emotion, range_=args.range,
                   goto_room=args.goto, item_id=args.item,
                   repeat=args.repeat, typer=typer)


def _guard_npc_alarm_data_win(args, parser, game_file):
    if args.key is None or args.instance is None:
        parser.error("--key (对象名) 和 --instance (实例 ID) 是必需的")
    npc.cmd_guard_npc_alarm(game_file, args.key, args.instance, text_key=args.text_key)


def _verify_nsid_data_win(args, parser, game_file):
    npc.cmd_verify_nsid(game_file, fix=args.fix)


def _verify_instances_data_win(args, parser, game_file):
    npc.cmd_verify_instances(game_file, fix=args.fix)


def _verify_code_data_win(args, parser, game_file):
    if args.key is None:
        parser.error("--key (代码条目名) 是必需的")
    _stable = verify.cmd_verify_code(game_file, args.key, show_asm=args.asm)
    if _stable is False:
        sys.exit(1)  # 往返不稳定（WARN）必须非零退出


def _diff_snapshots_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key (基线文件) 和 --value (对比文件) 是必需的")
    expected = None
    if getattr(args, "expected", None):
        if not getattr(args, "detail", False):
            parser.error("--expected 需要 --detail（范围判定基于资源级差异；"
                         "审核席 B P2-1：此前静默忽略 = 假绿）")
        exp_path = Path(args.expected).expanduser()
        if not exp_path.is_file():
            parser.error(f"--expected 文件不存在: {exp_path}")
        import json as _json
        expected = _json.loads(exp_path.read_text(encoding="utf-8"))
    d = verify.cmd_diff_snapshots(Path(args.key).expanduser(),
                                  Path(args.value).expanduser(),
                                  detail=bool(getattr(args, "detail", False)),
                                  expected=expected,
                                  utmt_timeout=(args.utmt_timeout
                                                if getattr(args, "utmt_timeout", None) is not None
                                                else 300))
    if d:
        sys.exit(1)  # P0（审核席 B）：范围外差异/结构差异必须非零退出——契约本体


def _smoke_test_data_win(args, parser, game_file):
    # 注意: --dir 在 data_win 语境下是游戏数据文件；存档目录走默认定位。
    # 定位失败时传 None：演练模式用临时目录，真实启动则由库层报错。
    try:
        save_dir = paths.find_save_dir(None)
    except FileNotFoundError:
        save_dir = None
    # x/y 用 CLI 保留的原始 None 判定（cli.py 已把全局默认改写成 320/240，
    # 直接读 args.x 会让 smoke 的 160/150 默认永不生效）
    res = verify.cmd_smoke_test(game_file, save_dir,
                   room_name=args.value or "room_torielroom",
                   obj_name=args.key or "obj_cactus",
                   x=args.x_raw if args.x_raw is not None else 160,
                   y=args.y_raw if args.y_raw is not None else 150,
                   timeout=args.timeout if args.timeout is not None else 120,
                   send_keys=args.keys or "external")
    # 阶段 1.1 三段裁决：pass=0 / fail=1 / unverified=2（未能验证，可重跑）
    if res.verdict == "unverified":
        sys.exit(2)
    if res.verdict != "pass":
        sys.exit(1)  # FAIL 必须非零退出，否则自动化无法感知


def _create_door_data_win(args, parser, game_file):
    if args.value is None or args.key is None:
        parser.error("--value (当前房间名) 和 --key (目标房间名) 是必需的")
    door.cmd_create_door(game_file, args.value, args.key,
                    args.x, args.y, args.spawn_x, args.spawn_y)


def _list_doors_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    door.cmd_list_doors(game_file, args.value)


def _remove_door_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    if not args.all and not ((args.x_raw is not None) and (args.y_raw is not None)):
        parser.error("--x 和 --y (坐标) 或 --all (全部移除) 是必需的")
    door.cmd_remove_door(game_file, args.value,
                    args.x if (args.x_raw is not None) else None,
                    args.y if (args.y_raw is not None) else None,
                    remove_all=args.all)


def _create_pit_data_win(args, parser, game_file):
    if args.value is None or args.key is None:
        parser.error("--value (当前房间名) 和 --key (目标房间名) 是必需的")
    door.cmd_create_pit(game_file, args.value, args.key,
                   args.x, args.y, args.spawn_x, args.spawn_y)


def _create_battle_data_win(args, parser, game_file):
    if args.value is None or args.key is None:
        parser.error("--value (房间名) 和 --key (battlegroup ID) 是必需的")
    try:
        bg_id = int(args.key)
    except ValueError:
        parser.error("--key 必须是数字 (battlegroup ID)")
    door.cmd_create_battle(game_file, args.value, bg_id,
                      border=args.border, x=args.x, y=args.y)


def _remove_obj_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    if args.instance is None and args.key is None:
        parser.error("--instance (实例 ID) 或 --key (对象名) 是必需的")
    room.cmd_remove_obj(game_file, args.value, args.key or "",
                   instance_id=args.instance, remove_all=args.all)


def _room_info_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    room.cmd_room_info(game_file, args.value)


def _create_room_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间内部名)")
    room.cmd_create_room(game_file, args.value, args.width, args.height,
                    args.speed, args.caption, args.bg_color)


def _set_room_bg_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    room.cmd_set_room_bg(game_file, args.value, args.index,
                    enable=utmt._bool_or_none(args.enable),
                    bg_name=args.bg,
                    foreground=utmt._bool_or_none(args.foreground),
                    x=(args.x if (args.x_raw is not None) else None),
                    y=(args.y if (args.y_raw is not None) else None),
                    speedx=args.speedx, speedy=args.speedy,
                    tiled_h=utmt._bool_or_none(args.tiled_h),
                    tiled_v=utmt._bool_or_none(args.tiled_v),
                    stretch=utmt._bool_or_none(args.stretch),
                    keep_bg_color=args.keep_bg_color)


def _set_room_solid_bg_data_win(args, parser, game_file):
    if args.value is None or args.color is None:
        parser.error("--value (房间名) 和 --color (6位hex RGB) 是必需的")
    try:
        room._parse_layers(args.layers)
    except ValueError as e:
        parser.error(str(e))
    room.cmd_set_room_solid_bg(game_file, args.value, args.color,
                          asset_name=args.asset_name,
                          layers=args.layers,
                          runtime=not args.no_runtime)


def _room_bg_info_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    room.cmd_room_bg_info(game_file, args.value)


def _set_room_prop_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    room.cmd_set_room_prop(game_file, args.value,
                      width=args.width, height=args.height,
                      speed=args.speed, caption=args.caption,
                      bg_color=args.bg_color,
                      persistent=args.persistent)


def _set_room_view_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    room.cmd_set_room_view(game_file, args.value, args.index,
                      enable=utmt._bool_or_none(args.enable),
                      view_w=args.view_w, view_h=args.view_h,
                      port_w=args.port_w, port_h=args.port_h,
                      follow=args.follow,
                      border_x=args.border_x, border_y=args.border_y)


def _list_game_bgs_data_win(args, parser, game_file):
    room.cmd_list_game_bgs(game_file, args.value or "")


def _create_bg_asset_data_win(args, parser, game_file):
    if args.value is None or args.image is None:
        parser.error("--value (背景名) 和 --image (PNG 路径) 是必需的")
    room.cmd_create_bg_asset(game_file, args.value, args.image)


def _gml_bg_data_win(args, parser, game_file):
    if args.value is None or args.bg is None:
        parser.error("--value (房间名) 和 --bg (背景名/ID) 是必需的")
    try:
        room._parse_layers(args.layers)
    except ValueError as e:
        parser.error(str(e))
    room.cmd_gml_bg(game_file, args.value, args.bg, args.slot,
               args.speedx, args.speedy,
               layers=args.layers, all_layers=args.all_layers,
               hide_above=args.hide_above,
               vtiled=(utmt._bool_or_none(args.tiled_v) is not False),
               foreground=(utmt._bool_or_none(args.foreground) is True))


def _remove_tile_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (房间名)")
    room.cmd_remove_tile(game_file, args.value, instance=args.instance)


def _handler_extract_data_win(args, parser, game_file):
    code.cmd_handler_extract(game_file, apply=args.apply)


def _append_code_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key (代码名) 和 --value (GML) 是必需的")
    code.cmd_code_append(game_file, args.key, args.value, value_is_file=args.file_path)


def _prepend_code_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key (代码名) 和 --value (GML) 是必需的")
    code.cmd_code_prepend(game_file, args.key, args.value, value_is_file=args.file_path)


def _batch_add_textentry_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (JSON 文件路径)")
    dialogue.cmd_batch_textdata(game_file, args.value,
                       face=args.face, emotion=args.emotion)


def _list_sprites_data_win(args, parser, game_file):
    sprite.cmd_sprite_list(game_file, args.limit)


def _search_sprite_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (搜索关键词)")
    sprite.cmd_sprite_search(game_file, args.value, args.limit)


def _get_obj_data_win(args, parser, game_file):
    if args.key is None:
        parser.error("--key 是必需的 (对象名称)")
    sprite.cmd_obj_get(game_file, args.key)


def _set_obj_sprite_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key (对象名) 和 --value (精灵名) 是必需的")
    sprite.cmd_obj_set_sprite(game_file, args.key, args.value)


def _list_textures_data_win(args, parser, game_file):
    sprite.cmd_texture_list(game_file, args.limit)


def _export_sprite_data_win(args, parser, game_file):
    if args.key is None:
        parser.error("--key 是必需的 (精灵名)")
    if args.json:
        sprite._export_sprite_json(game_file, args.key)
    else:
        if args.value is None:
            parser.error("--value 是必需的 (路径)")
        # --value 以 .png 结尾且未显式指定 --frame 时，按"单帧导出到文件"处理
        if args.frame is not None:
            frame = args.frame
        elif args.value.lower().endswith(".png"):
            frame = 0
        else:
            frame = -1
        sprite.cmd_sprite_export(game_file, args.key, args.value, frame=frame)


def _replace_sprite_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key (精灵名) 和 --value (PNG 路径) 是必需的")
    sprite.cmd_sprite_replace(game_file, args.key, args.value, frame=args.frame if args.frame is not None else 0, all_frames=args.all)


def _duplicate_sprite_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key (源精灵名) 和 --value (新精灵名) 是必需的")
    sprite.cmd_sprite_duplicate(game_file, args.key, args.value)


def _preview_sprite_data_win(args, parser, game_file):
    if args.key is None:
        parser.error("--key 是必需的 (精灵名)")
    sprite.cmd_sprite_preview(game_file, args.key)


def _colorize_sprite_data_win(args, parser, game_file):
    if args.key is None or args.value is None or args.hue_from is None or args.hue_to is None:
        parser.error("--key (源), --value (目标名), --hue-from (如 180-260), --hue-to (目标色相) 是必需的")
    try:
        hf = tuple(float(x) / 360.0 for x in args.hue_from.split("-"))
    except Exception:
        parser.error("--hue-from 格式错误，应为 \"180-260\"")
    sprite.cmd_sprite_colorize(game_file, args.key, args.value, hue_from=hf, hue_to=args.hue_to)


def _export_texture_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (输出目录)")
    sprite.cmd_texture_export(game_file, args.key, args.value)


def _replace_texture_data_win(args, parser, game_file):
    if args.key is None or args.value is None:
        parser.error("--key (纹理名) 和 --value (PNG 路径) 是必需的")
    sprite.cmd_texture_replace(game_file, args.key, args.value)


def _dump_sprites_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (输出目录)")
    sprite.cmd_sprite_dump_all(game_file, args.value)


def _cjk_font_data_win(args, parser, game_file):
    if args.value is None:
        parser.error("--value 是必需的 (font_cjk_build.py 输出目录)")
    build_dir = Path(args.value).expanduser()
    if state.PREVIEW:
        with tempfile.TemporaryDirectory(prefix="deterline-font-") as directory:
            ok = cjk.cmd_cjk_font(game_file, build_dir, Path(directory))
    else:
        work_dir = Path(args.work_dir).expanduser() if args.work_dir else None
        ok = cjk.cmd_cjk_font(game_file, build_dir, work_dir)
    if not ok:
        sys.exit(1)



def _cjk_trigger_data_win(args, parser, game_file):
    if args.text is None:
        parser.error("--text 是必需的 (对话文本)")
    if not cjk.cmd_cjk_trigger(game_file, args.room, args.object,
                           220 if args.x_raw is None else args.x_raw,
                           330 if args.y_raw is None else args.y_raw,
                           31 if args.typer is None else args.typer, args.text,
                           wrap=not args.no_wrap,
                           width_room_px=args.width,
                           glyphs_json=(Path(args.glyphs)
                                        if getattr(args, "glyphs", None) else None)):
        sys.exit(1)  # Step_1 字节级体检 WARN 必须非零退出


def _cjk_check_data_win(args, parser, game_file):
    if args.text is None and args.value is None:
        parser.error("--text 传文本 或 --value 传文本文件路径，二选一")
    if args.text is not None and args.value is not None:
        parser.error("--text 与 --value 互斥（复核 P2-3：并给时此前静默 --value 胜）")
    cjk.cmd_cjk_check(args.text,
                      Path(args.glyphs) if args.glyphs else None,
                      Path(args.value) if args.value else None)


def _list_file0(args, parser, save_dir):
    file0.cmd_file0_list(save_dir)


def _find_file0(args, parser, save_dir):
    if args.value is None:
        parser.error("--value 是必需的 (搜索目标值)")
    file0.cmd_file0_find(save_dir, args.value)


def _get_file0(args, parser, save_dir):
    if not args.key:
        parser.error("--key 是必需的")
    file0.cmd_file0_get(save_dir, args.key)


def _set_file0(args, parser, save_dir):
    if not args.key or args.value is None:
        parser.error("--key 和 --value 是必需的")
    file0.cmd_file0_set(save_dir, args.key, args.value)


def _list_ini(args, parser, save_dir):
    inifile.cmd_ini_list(save_dir)


def _room_list_ini(args, parser, save_dir):
    room.cmd_room_list(args.value or "")


def _get_ini(args, parser, save_dir):
    if not args.key:
        parser.error("--key 是必需的")
    inifile.cmd_ini_get(save_dir, args.section, args.key)


def _set_ini(args, parser, save_dir):
    if not args.key or args.value is None:
        parser.error("--key 和 --value 是必需的")
    inifile.cmd_ini_set(save_dir, args.section, args.key, args.value)


def _find_ini(args, parser, save_dir):
    print("find 仅支持 file0 (在 INI 中用 get 或 list)", file=sys.stderr)
    sys.exit(1)


def _undo_ini(args, parser, save_dir):
    if not args.value:
        parser.error("--value 是必需的 (ini, file0, 或 data_win)")
    save_cmds.cmd_undo(save_dir, args.value, backup_ts=args.backup,
             dir_override=args.dir)


def _list_backups_ini(args, parser, save_dir):
    if not args.value:
        parser.error("--value 是必需的 (ini, file0, 或 data_win)")
    save_cmds.cmd_list_backups(save_dir, args.value, dir_override=args.dir)


def _create_system_info_ini(args, parser, save_dir):
    if args.value is None:
        parser.error("--value 是必需的 (962 或 963)")
    save_cmds.cmd_create_system_info(save_dir, args.value)


def _quest_init_ini(args, parser, save_dir):
    flag_idx = args.flag if args.flag is not None else config.FLAG_CUSTOM_START
    dialogue.cmd_quest_init(save_dir, flag_idx)


def _quest_status_ini(args, parser, save_dir):
    dialogue.cmd_quest_status(save_dir)


def _reset_all_ini(args, parser, save_dir):
    save_cmds.cmd_reset_all(save_dir)


def _experiment_snapshot_ini(args, parser, save_dir):
    save_cmds.cmd_experiment_snapshot(save_dir, args.value)


def _experiment_list_ini(args, parser, save_dir):
    save_cmds.cmd_experiment_list(save_dir)


def _experiment_restore_ini(args, parser, save_dir):
    if not args.value:
        parser.error("--value 是必需的 (快照标签)")
    save_cmds.cmd_experiment_restore(save_dir, args.value)


def _reset_flags_ini(args, parser, save_dir):
    save_cmds.cmd_reset_flags(save_dir)

COMMANDS = {
    "get": {"file0": _get_file0, "ini": _get_ini},
    "set": {"file0": _set_file0, "ini": _set_ini},
    "list": {"file0": _list_file0, "ini": _list_ini},
    "find": {"file0": _find_file0, "ini": _find_ini},
    "reset-flags": {"ini": _reset_flags_ini},
    "reset-all": {"ini": _reset_all_ini},
    "room-list": {"ini": _room_list_ini},
    "create-system-info": {"ini": _create_system_info_ini},
    "undo": {"any": _undo_ini},
    "list-backups": {"any": _list_backups_ini},
    "list-strings": {"data_win": _list_strings_data_win},
    "get-string": {"data_win": _get_string_data_win},
    "set-string": {"data_win": _set_string_data_win},
    "add-string": {"data_win": _add_string_data_win},
    "delete-string": {"data_win": _delete_string_data_win},
    "replace-string": {"data_win": _replace_string_data_win},
    "search-strings": {"data_win": _search_strings_data_win},
    "list-codes": {"data_win": _list_codes_data_win},
    "decompile-code": {"data_win": _decompile_code_data_win},
    "replace-code": {"data_win": _replace_code_data_win},
    "find-replace-code": {"data_win": _find_replace_code_data_win},
    "append-code": {"data_win": _append_code_data_win},
    "prepend-code": {"data_win": _prepend_code_data_win},
    "search-textdata": {"data_win": _search_textdata_data_win},
    "add-textentry": {"data_win": _add_textentry_data_win},
    "update-textentry": {"data_win": _update_textentry_data_win},
    "delete-textentry": {"data_win": _delete_textentry_data_win},
    "batch-add-textentry": {"data_win": _batch_add_textentry_data_win},
    "guided-add-dialogue": {"data_win": _guided_add_dialogue_data_win},
    "search-vars": {"data_win": _search_vars_data_win},
    "search-code": {"data_win": _search_vars_data_win},
    "create-script": {"data_win": _create_script_data_win},
    "room-objects": {"data_win": _room_objects_data_win},
    "search-sctext": {"data_win": _search_sctext_data_win},
    "spawn-obj": {"data_win": _spawn_obj_data_win},
    "remove-obj": {"data_win": _remove_obj_data_win},
    "npc-dialogue": {"data_win": _npc_dialogue_data_win},
    "npc-choice": {"data_win": _npc_choice_data_win},
    "guard-npc-alarm": {"data_win": _guard_npc_alarm_data_win},
    "quest-init": {"ini": _quest_init_ini},
    "quest-status": {"ini": _quest_status_ini},
    "sandbox-restore": {"any": _sandbox_restore},
    "list-sprites": {"data_win": _list_sprites_data_win},
    "search-sprite": {"data_win": _search_sprite_data_win},
    "get-obj": {"data_win": _get_obj_data_win},
    "set-obj-sprite": {"data_win": _set_obj_sprite_data_win},
    "list-textures": {"data_win": _list_textures_data_win},
    "export-sprite": {"data_win": _export_sprite_data_win},
    "replace-sprite": {"data_win": _replace_sprite_data_win},
    "duplicate-sprite": {"data_win": _duplicate_sprite_data_win},
    "preview-sprite": {"data_win": _preview_sprite_data_win},
    "colorize-sprite": {"data_win": _colorize_sprite_data_win},
    "export-texture": {"data_win": _export_texture_data_win},
    "replace-texture": {"data_win": _replace_texture_data_win},
    "dump-sprites": {"data_win": _dump_sprites_data_win},
    "experiment-snapshot": {"ini": _experiment_snapshot_ini},
    "experiment-list": {"ini": _experiment_list_ini},
    "experiment-restore": {"ini": _experiment_restore_ini},
    "room-info": {"data_win": _room_info_data_win},
    "create-room": {"data_win": _create_room_data_win},
    "set-room-bg": {"data_win": _set_room_bg_data_win},
    "set-room-prop": {"data_win": _set_room_prop_data_win},
    "set-room-view": {"data_win": _set_room_view_data_win},
    "list-game-bgs": {"data_win": _list_game_bgs_data_win},
    "create-bg-asset": {"data_win": _create_bg_asset_data_win},
    "gml-bg": {"data_win": _gml_bg_data_win},
    "set-room-solid-bg": {"data_win": _set_room_solid_bg_data_win},
    "room-bg-info": {"data_win": _room_bg_info_data_win},
    "remove-tile": {"data_win": _remove_tile_data_win},
    "handler-extract": {"data_win": _handler_extract_data_win},
    "create-door": {"data_win": _create_door_data_win},
    "list-doors": {"data_win": _list_doors_data_win},
    "remove-door": {"data_win": _remove_door_data_win},
    "create-pit": {"data_win": _create_pit_data_win},
    "create-battle": {"data_win": _create_battle_data_win},
    "verify-nsid": {"data_win": _verify_nsid_data_win},
    "verify-instances": {"data_win": _verify_instances_data_win},
    "verify-code": {"data_win": _verify_code_data_win},
    "smoke-test": {"data_win": _smoke_test_data_win},
    "diff-snapshots": {"data_win": _diff_snapshots_data_win},
    "backup-index": {"any": _backup_index},
    "backup-prune": {"any": _backup_prune},
    "prune-purge": {"any": _prune_purge},
    "set-derived": {"any": _set_derived},
    "cjk-font": {"data_win": _cjk_font_data_win},
    "cjk-trigger": {"data_win": _cjk_trigger_data_win},
    "cjk-check": {"data_win": _cjk_check_data_win},
    "doctor": {"any": _doctor},
    "recovery-scan": {"any": _recovery_scan},
    "recovery-apply": {"any": _recovery_apply},
    "recovery-clean": {"any": _recovery_clean},
    "md5": {"any": _md5},
    "storyline-plan": {"data_win": _storyline_plan_data_win},
    "storyline-contract": {"any": _storyline_contract_any},
    "storyline-geometry": {"data_win": _storyline_geometry_data_win},
    "storyline-build": {"any": _storyline_build_any},
    "storyline-apply": {"any": _storyline_apply_any},
    "storyline-undo": {"any": _storyline_undo_any},
    "storyline-compose": {"any": _storyline_compose_any},
    "storyline-pack": {"any": _storyline_pack_any},
    "storyline-start": {"any": _storyline_start_any},
    "workbench": {"any": _workbench_any},
    "visual": {"any": _visual_any},
    "authoring": {"any": _authoring_any},
}

# Query commands keep reading the source by default; --sandbox/--workspace select a copy.
GAME_QUERIES = {
    "list-strings", "get-string", "search-strings", "list-codes", "decompile-code",
    "search-textdata", "search-vars", "search-code", "room-objects", "search-sctext",
    "verify-code", "diff-snapshots", "list-doors", "room-info", "list-game-bgs",
    "room-bg-info", "list-sprites", "search-sprite", "get-obj", "list-textures",
    "export-sprite", "preview-sprite", "export-texture", "dump-sprites", "cjk-check",
    "storyline-plan",
}


def edits_game(args) -> bool:
    if args.action in {"verify-nsid", "verify-instances"}:
        return args.fix
    if args.action == "handler-extract":
        return args.apply
    if args.action in {"replace-code", "find-replace-code"} and args.dry_run:
        return False
    return args.action not in GAME_QUERIES
