"""wishboard 命令行入口。"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

from . import __version__
from .checkpoint import CheckpointError, CheckpointManager
from .circuit import CircuitError, load_ir_file
from .config import home_dir
from .driver import (
    DriverError,
    LcedaDriver,
    close_tracked_session,
    run_autoroute,
    run_build,
    run_close,
    run_evidence,
    run_export,
    run_init,
    run_measure,
)
from .kb import list_blocks, load_rules
from .layout import LayoutCheckError, check_pcb_file, resolve_pcb
from .lceda import LcedaClient, LcedaError, detect_lceda
from .qa import QAError, QAService
from .runstore import RunNotFoundError, RunStore
from .spec import (
    A_FIELDS,
    apply_answers,
    apply_defaults,
    check_conflicts,
    completeness,
    decision_card,
    load_spec,
    new_spec,
    save_spec,
    validate_structured,
)
from .watchdog import Watchdog


def _print(obj) -> None:
    if isinstance(obj, str):
        print(obj)
    else:
        print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


# --------------------------------------------------------------------------- doctor
def cmd_doctor(args) -> int:
    store = RunStore()
    print(f"WishBoard {__version__}")
    print(f"Python    : {platform.python_version()} ({sys.executable})")
    print(f"状态目录  : {store.home}")
    client = LcedaClient()
    cmd = client.resolve()
    if not cmd:
        print("lceda-pro : 未找到（请安装嘉立创 EDA 专业版 v4.1.118+ 桌面客户端，或设置 LCEDA_PRO_BIN）")
        return 0
    print(f"lceda-pro : {' '.join(cmd)}")
    try:
        ver = client.version()
        if ver:
            print(f"版本      : {ver}")
    except LcedaError as exc:
        print(f"版本      : 读取失败 — {exc}")
    try:
        env = client.doctor()
        val = env.value or {}
        print(f"doctor    : ok={env.ok} connected={val.get('connected')} versionMatch={val.get('versionMatch')}")
    except LcedaError as exc:
        print(f"doctor    : 调用失败 — {exc}")
    try:
        m = client.mode_query()
        print(f"运行模式  : {(m.value or {}).get('mode', '未知')}")
    except LcedaError as exc:
        print(f"运行模式  : 调用失败 — {exc}")
    return 0


# --------------------------------------------------------------------------- run / status
def cmd_run_start(args) -> int:
    store = RunStore()
    state = store.new_run(title=args.title, wish=args.wish or "", workspace=args.workspace)
    print(f"已创建运行 {state['id']}")
    print(f"  工作区: {state['workspace']}")
    if args.spec:
        spec = load_spec(args.spec) if Path(args.spec).is_file() else new_spec(args.wish or "")
        comp = completeness(spec)
        print(f"  规格  : {comp['resolved']}/{comp['total']} 已确定；缺失 {comp['missing'] or '无'}")
    if args.wish:
        spec = new_spec(args.wish)
        card = decision_card(spec)
        print(f"  决策卡: {len(card['questions'])} 个 A 类必答项待确认（wishboard spec card 可查看）")
    return 0


def cmd_run_list(args) -> int:
    store = RunStore()
    runs = store.list_runs()
    if not runs:
        print("尚无运行记录")
        return 0
    for r in runs:
        print(f"{r['id']}  [{r.get('stage')}]  {r.get('title')}  grade={r.get('grade') or '-'}  paused={r.get('paused')}")
    return 0


def cmd_status(args) -> int:
    store = RunStore()
    state = store.load_state(args.run)
    events = store.read_events(state["id"])
    state = dict(state)
    state["event_count"] = len(events)
    print(f"运行 {state['id']} · {state['title']}")
    print(f"  愿望  : {state.get('wish') or '—'}")
    print(f"  阶段  : {state.get('stage')}   状态: {state.get('status')}   暂停: {state.get('paused')}   定级: {state.get('grade') or '未定级'}")
    print(f"  工作区: {state.get('workspace')}")
    print(f"  检查点: {len(state.get('checkpoints') or [])} 个（最新 {state.get('latest_checkpoint') or '—'}）")
    print(f"  事件数: {len(events)}")
    return 0


# --------------------------------------------------------------------------- narrate / stage / grade
def cmd_narrate(args) -> int:
    store = RunStore()
    rid = store.resolve(args.run)
    if args.stage:
        store.set_stage(rid, args.stage)
    ev = store.append_event(rid, kind=args.kind, message=args.message, ok=args.ok)
    print(f"[{ev['stage']}] {ev['message']}")
    return 0


def cmd_stage(args) -> int:
    store = RunStore()
    rid = store.resolve(args.run)
    store.set_stage(rid, args.stage)
    print(f"阶段 → {args.stage}")
    return 0


def cmd_grade(args) -> int:
    store = RunStore()
    rid = store.resolve(args.run)
    store.set_grade(rid, args.grade)
    print(f"定级 → {args.grade}")
    return 0


# --------------------------------------------------------------------------- checkpoint / rollback / pause
def cmd_checkpoint_create(args) -> int:
    store = RunStore()
    mgr = CheckpointManager(store)
    m = mgr.create(args.run, label=args.label, note=args.note or "")
    print(f"检查点 {m['name']} 已创建：{m['file_count']} 个文件，{m['total_size']} 字节")
    return 0


def cmd_checkpoint_list(args) -> int:
    store = RunStore()
    mgr = CheckpointManager(store)
    cks = mgr.list(args.run)
    if not cks:
        print("尚无检查点")
        return 0
    for c in cks:
        print(f"{c['name']:24s}  {c['file_count']:>4} 文件  {c['created_at']}  {c.get('note') or ''}")
    return 0


def cmd_rollback(args) -> int:
    store = RunStore()
    # 回滚前先关闭本次运行自己的 EDA 会话，避免编辑器双向同步覆盖刚还原的磁盘文件
    closed = close_tracked_session(store, args.run)
    mgr = CheckpointManager(store)
    res = mgr.rollback(args.run, checkpoint=args.to)
    print(f"已回滚到 {res['checkpoint']}（还原 {res['restored_files']} 个文件）")
    if closed:
        print("已先关闭本次运行的 lceda-pro 会话；请重新执行 `wishboard lceda init` 打开回滚后的工程。")
    return 0


def cmd_pause(args) -> int:
    store = RunStore()
    rid = store.resolve(args.run)
    state = store.set_paused(rid, paused=not args.resume)
    print("已暂停" if state["paused"] else "已继续")
    return 0


# --------------------------------------------------------------------------- qa
def cmd_qa(args) -> int:
    store = RunStore()
    svc = QAService(store)
    if args.qa_cmd == "report":
        report = svc.report(args.run)
        print(report["markdown"])
        return 0
    if args.qa_cmd == "record":
        p = Path(args.file)
        if not p.is_file():
            print(f"错误: 找不到证据文件 {p}", file=sys.stderr)
            return 1
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"错误: 证据文件不是合法 JSON — {exc}", file=sys.stderr)
            return 1
        try:
            res = svc.record(payload, args.run)
        except QAError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 1
        _print(res)
        return 0
    if args.qa_cmd == "diff":
        res = svc.diff(args.run, args.a, args.b)
        _print(res)
        return 0
    if args.qa_cmd == "export":
        res = svc.export(args.run, out_dir=args.out)
        _print(res)
        return 0
    return 2


# --------------------------------------------------------------------------- spec
def cmd_spec(args) -> int:
    if args.spec_cmd == "init":
        spec = new_spec(args.wish)
        save_spec(spec, args.output)
        print(f"已写入 {args.output}（{len(A_FIELDS)} 个 A 类必答字段待填）")
        return 0
    if args.spec_cmd == "card":
        spec = load_spec(args.file)
        card = decision_card(spec)
        print(f"充分性：{card['completeness']['resolved']}/{card['completeness']['total']}  可生成：{card['ready_to_generate']}")
        for i, q in enumerate(card["questions"], 1):
            print(f"\n[{i}] {q['title']}（{q['field']}）\n    {q['question']}\n    为什么问：{q['why']}")
            for o in q["options"]:
                mark = " ★推荐" if o.get("recommended") else ""
                print(f"      - {o['value']}: {o['label']} — {o['tradeoff']}{mark}")
            if q.get("placeholder"):
                print(f"      示例：{q['placeholder']}")
        for c in card["conflicts"]:
            print(f"\n冲突 {c['id']}: {c['desc']} → {c['fix']}")
        return 0
    if args.spec_cmd == "answer":
        spec = load_spec(args.file)
        answers = json.loads(args.answers)
        apply_answers(spec, answers)
        save_spec(spec, args.file)
        card = decision_card(spec)
        print(f"已写入答案；充分性 {card['completeness']['resolved']}/{card['completeness']['total']}，可生成：{card['ready_to_generate']}")
        return 0
    if args.spec_cmd == "defaults":
        spec = load_spec(args.file)
        apply_defaults(spec)
        save_spec(spec, args.file)
        card = decision_card(spec)
        print(f"已为缺失项填入推荐默认值；可生成：{card['ready_to_generate']}")
        return 0
    if args.spec_cmd == "check":
        spec = load_spec(args.file)
        errors = validate_structured(spec)
        card = decision_card(spec)
        _print({"completeness": card["completeness"], "conflicts": check_conflicts(spec), "errors": errors,
                "ready_to_generate": card["ready_to_generate"] and not errors})
        return 0 if not errors else 1
    return 2


# --------------------------------------------------------------------------- kb
def cmd_kb(args) -> int:
    if args.kb_cmd == "list":
        blocks = list_blocks(args.kind)
        for b in blocks:
            print(f"{b['id']:26s} [{b['kind']:10s}] {b.get('name', '')}  verification={b.get('verification')}")
        print(f"共 {len(blocks)} 条")
        return 0
    if args.kb_cmd == "rules":
        rules = load_rules().get("rules", [])
        for r in rules:
            print(f"{r['id']:3s} [{r.get('group', '')}/{r.get('check_type', '-')}] {r.get('title', '')}")
        return 0
    return 2


# --------------------------------------------------------------------------- cases
def _validate_case_dir(cases_root: Path) -> list[dict]:
    results: list[dict] = []
    if not cases_root.is_dir():
        return [{"id": str(cases_root), "ok": False, "errors": ["cases 目录不存在"]}]
    for d in sorted(p for p in cases_root.iterdir() if p.is_dir()):
        errs: list[str] = []
        cf = d / "case.json"
        data = None
        if not cf.is_file():
            errs.append("缺少 case.json")
        else:
            try:
                data = json.loads(cf.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                errs.append(f"case.json 不是合法 JSON: {exc}")
        if isinstance(data, dict):
            if data.get("id") != d.name:
                errs.append(f"id 与目录名不一致：{data.get('id')!r} != {d.name!r}")
            if not str(data.get("prompt", "")).strip():
                errs.append("prompt 为空")
            if data.get("type") not in {"normal_e2e", "incremental_rev", "infeasible", "ambiguous_wish", "out_of_scope"}:
                errs.append(f"未知 type: {data.get('type')!r}")
            expect = data.get("expect")
            if not isinstance(expect, dict) or not expect:
                errs.append("expect 缺失或为空")
            replay = data.get("replay") or {}
            if replay.get("available") and not (d / replay.get("transcript", "")).is_file():
                errs.append("replay.available=true 但 transcript 文件不存在")
        results.append({"id": d.name, "ok": not errs, "errors": errs})
    return results


def cmd_case(args) -> int:
    if args.case_cmd == "list":
        root = Path(args.dir)
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            cf = d / "case.json"
            if cf.is_file():
                data = json.loads(cf.read_text(encoding="utf-8"))
                print(f"{data.get('id'):24s} {data.get('type'):16s} {data.get('title', '')}")
        return 0
    if args.case_cmd == "validate":
        res = _validate_case_dir(Path(args.dir))
        bad = [r for r in res if not r["ok"]]
        for r in res:
            print(("PASS " if r["ok"] else "FAIL ") + r["id"] + ((" — " + "; ".join(r["errors"])) if r["errors"] else ""))
        if args.replay:
            print(f"replay 模式：{len(res) - len(bad)}/{len(res)} 个案例结构有效；逐条回放需先采集 transcript（录制真实 lceda-pro 运行后可用）。")
        print(f"合计 {len(res)} 个案例，通过 {len(res) - len(bad)}，失败 {len(bad)}")
        return 0 if not bad else 1
    return 2


# --------------------------------------------------------------------------- dashboard
def cmd_dashboard(args) -> int:
    import webbrowser

    from .dashboard import serve

    store = RunStore()
    host = args.host
    if not args.no_browser:
        webbrowser.open(f"http://{host}:{args.port}/")
    serve(store, host=host, port=args.port, verbose=args.verbose)
    return 0


# --------------------------------------------------------------------------- lceda 驱动 / passthrough
def cmd_lceda(args) -> int:
    client = LcedaClient()
    try:
        if args.lceda_cmd == "detect":
            _print(detect_lceda(probe=not getattr(args, "no_probe", False)))
            return 0
        if args.lceda_cmd == "doctor":
            _print(client.doctor().raw)
            return 0
        if args.lceda_cmd == "mode":
            _print(client.mode_query().raw)
            return 0
        if args.lceda_cmd == "version":
            print(client.version() or "未知版本")
            return 0
        store = RunStore()
        if args.lceda_cmd == "init":
            res = run_init(store, args.run, name=args.name)
            _print(res)
            return 0
        if args.lceda_cmd == "tree":
            rid = store.resolve(args.run)
            state = store.load_state(rid)
            sid = state.get("session_id")
            if not sid:
                raise DriverError("当前运行尚未打开 lceda-pro 会话，请先执行 `wishboard lceda init`")
            _print(LcedaDriver().wait_project_ready(str(sid), settle_ms=0, wait_ms=8000))
            return 0
        if args.lceda_cmd == "build":
            if args.ir and args.circuit:
                raise DriverError("--ir 与 --circuit 只能二选一")
            ir = load_ir_file(args.ir) if args.ir else None
            res = run_build(
                store, args.run, circuit=args.circuit, ir=ir,
                ir_source=str(Path(args.ir)) if args.ir else None,
                board=args.board, checkpoint=not args.no_checkpoint,
            )
            _print(res)
            return 0
        if args.lceda_cmd == "evidence":
            _print(run_evidence(store, args.run, board=args.board))
            return 0
        if args.lceda_cmd == "export":
            _print(run_export(store, args.run, board=args.board, prefix=args.prefix, include_3d=args.include_3d))
            return 0
        if args.lceda_cmd == "autoroute":
            widths = json.loads(args.widths) if args.widths else None
            res = run_autoroute(
                store, args.run, board=args.board, mode=args.mode, timeout_s=args.timeout,
                widths=widths, checkpoint=not args.no_checkpoint,
            )
            _print(res)
            return 0
        if args.lceda_cmd == "measure":
            _print(run_measure(store, args.run, board=args.board))
            return 0
        if args.lceda_cmd == "close":
            _print(run_close(store, args.run))
            return 0
        if args.lceda_cmd == "layout-check":
            rid = None
            pcb_path = None
            if args.pcb:
                pcb_path = Path(args.pcb).expanduser().resolve()
            if args.run or not pcb_path:
                rid = store.resolve(args.run)
                state = store.load_state(rid)
                if pcb_path is None:
                    pcb_path = resolve_pcb(state["workspace"], args.board)
                    if pcb_path is None:
                        raise LayoutCheckError(f"工作区 {state['workspace']} 下没有找到匹配的 pcb/*.epcb2")
            report = check_pcb_file(pcb_path)
            out_path = None
            if args.out:
                out_path = Path(args.out).expanduser().resolve()
            elif rid:
                out_path = store.run_dir(rid) / "artifacts" / "layout_check.json"
            if out_path:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            if args.json:
                _print(report)
            else:
                sm = report["summary"]
                print(f"布局/DFA 检查: {sm['status'].upper()}  "
                      f"(器件 {sm['components']}，丝印 {sm['strings']}，走线 {sm.get('tracks', 0)}，"
                      f"fail {sm['fails']} / warn {sm['warns']})")
                for c in report["checks"]:
                    print(f"  {c['id']} {c['name']}: {c['status'].upper()}")
                for f in report["findings"]:
                    print(f"  [{f['severity'].upper()}] {f['code']}: {f['message']}")
                if out_path:
                    print(f"报告: {out_path}")
            return 0 if report["ok"] else 1
    except (LcedaError, DriverError, CircuitError, LayoutCheckError, json.JSONDecodeError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    return 2


# --------------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="wishboard", description="许愿板 WishBoard — 托管式硬件 Agent 侧车")
    p.add_argument("--version", action="version", version=f"wishboard {__version__}")
    p.add_argument("--mcp", choices=["stdio", "http"], help="以 MCP 服务器模式运行（当前支持 stdio）")
    p.add_argument("--mcp-port", type=int, default=0, help=argparse.SUPPRESS)

    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("doctor", help="检查 Python / 状态目录 / lceda-pro 环境")
    sp.set_defaults(func=cmd_doctor)

    # run
    p_run = sub.add_parser("run", help="管理运行")
    run_sub = p_run.add_subparsers(dest="run_cmd", required=True)
    s = run_sub.add_parser("start", help="新建一次运行")
    s.add_argument("--title", default="untitled")
    s.add_argument("--wish", default="")
    s.add_argument("--workspace", default=None)
    s.add_argument("--spec", default=None, help="已有 BoardSpec 文件（可选）")
    s.set_defaults(func=cmd_run_start)
    s = run_sub.add_parser("list", help="列出运行")
    s.set_defaults(func=cmd_run_list)

    s = sub.add_parser("status", help="查看当前运行状态")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("narrate", help="向旁观时间线推送一条动作字幕")
    s.add_argument("message")
    s.add_argument("--run", default=None)
    s.add_argument("--stage", default=None)
    s.add_argument("--kind", default="narrate")
    s.add_argument("--ok", default=None, type=lambda v: v.lower() in {"1", "true", "yes"})
    s.set_defaults(func=cmd_narrate)

    s = sub.add_parser("stage", help="切换当前阶段")
    s.add_argument("stage")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_stage)

    s = sub.add_parser("grade", help="设置可行性定级 A/B/C")
    s.add_argument("grade", choices=["A", "B", "C", "a", "b", "c"])
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_grade)

    p_ck = sub.add_parser("checkpoint", help="检查点")
    ck_sub = p_ck.add_subparsers(dest="ck_cmd", required=True)
    c = ck_sub.add_parser("create", help="创建检查点")
    c.add_argument("label")
    c.add_argument("--note", default="")
    c.add_argument("--run", default=None)
    c.set_defaults(func=cmd_checkpoint_create)
    c = ck_sub.add_parser("list", help="列出检查点")
    c.add_argument("--run", default=None)
    c.set_defaults(func=cmd_checkpoint_list)

    s = sub.add_parser("rollback", help="回滚到检查点")
    s.add_argument("--to", default=None, help="检查点名/序号；省略则回滚到最新")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_rollback)

    s = sub.add_parser("pause", help="暂停（或用 --resume 继续）")
    s.add_argument("--resume", action="store_true")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_pause)

    p_qa = sub.add_parser("qa", help="QA 报告 / diff / 导出")
    qa_sub = p_qa.add_subparsers(dest="qa_cmd", required=True)
    q = qa_sub.add_parser("report")
    q.add_argument("--run", default=None)
    q.set_defaults(func=cmd_qa)
    q = qa_sub.add_parser("record", help="把校验证据（ERC/DRC/网表/板级/BOM/实板）合并写入 verification.json")
    q.add_argument("file", help="证据 JSON 文件，格式见 kb/verification.example.json")
    q.add_argument("--run", default=None)
    q.set_defaults(func=cmd_qa)
    q = qa_sub.add_parser("diff")
    q.add_argument("a")
    q.add_argument("b")
    q.add_argument("--run", default=None)
    q.set_defaults(func=cmd_qa)
    q = qa_sub.add_parser("export")
    q.add_argument("--run", default=None)
    q.add_argument("--out", default=None)
    q.set_defaults(func=cmd_qa)

    p_spec = sub.add_parser("spec", help="BoardSpec 与决策卡")
    spec_sub = p_spec.add_subparsers(dest="spec_cmd", required=True)
    s = spec_sub.add_parser("init", help="新建 BoardSpec 文件")
    s.add_argument("wish")
    s.add_argument("-o", "--output", default="spec.json")
    s.set_defaults(func=cmd_spec)
    s = spec_sub.add_parser("card", help="打印缺失 A 类字段的决策卡")
    s.add_argument("file")
    s.set_defaults(func=cmd_spec)
    s = spec_sub.add_parser("answer", help="写入答案（JSON 对象，键为字段路径）")
    s.add_argument("file")
    s.add_argument("answers", help='例如 \'{"mcu":"esp32_c3_mini"}\'')
    s.set_defaults(func=cmd_spec)
    s = spec_sub.add_parser("defaults", help="为缺失字段填入推荐默认值")
    s.add_argument("file")
    s.set_defaults(func=cmd_spec)
    s = spec_sub.add_parser("check", help="校验 spec 的充分性、冲突与枚举")
    s.add_argument("file")
    s.set_defaults(func=cmd_spec)

    p_kb = sub.add_parser("kb", help="知识库")
    kb_sub = p_kb.add_subparsers(dest="kb_cmd", required=True)
    k = kb_sub.add_parser("list")
    k.add_argument("--kind", choices=["functional", "layout"], default=None)
    k.set_defaults(func=cmd_kb)
    k = kb_sub.add_parser("rules")
    k.set_defaults(func=cmd_kb)

    p_case = sub.add_parser("case", help="测试案例")
    case_sub = p_case.add_subparsers(dest="case_cmd", required=True)
    c = case_sub.add_parser("list")
    c.add_argument("--dir", default="cases")
    c.set_defaults(func=cmd_case)
    c = case_sub.add_parser("validate")
    c.add_argument("--dir", default="cases")
    c.add_argument("--replay", action="store_true")
    c.set_defaults(func=cmd_case)

    s = sub.add_parser("dashboard", help="启动本地旁观驾驶舱")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(func=cmd_dashboard)

    p_l = sub.add_parser("lceda", help="lceda-pro 官方 CLI 与管理式编排驱动")
    l_sub = p_l.add_subparsers(dest="lceda_cmd", required=True)
    l_sub.add_parser("doctor").set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("detect", help="只读探测客户端：发行版/安装目录/可执行文件/版本/是否在 PATH")
    s.add_argument("--no-probe", action="store_true", help="不跑 --help，只用路径与 version 文件判断")
    s.set_defaults(func=cmd_lceda)
    l_sub.add_parser("mode").set_defaults(func=cmd_lceda)
    l_sub.add_parser("version").set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("init", help="在工作区生成/复用 .eprj3 骨架并打开 headless 会话")
    s.add_argument("--name", default=None, help="工程名（默认 WishBoard）")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("tree", help="读取当前工程文档树（板子/原理图/图页/PCB）")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("build", help="按结构化 IR 在空骨架上自动写入电路、导入 PCB、建板框并布局")
    s.add_argument("--circuit", choices=["minimal_blinky"], default=None, help="内置电路（缺省且未给 --ir 时用 minimal_blinky）")
    s.add_argument("--ir", metavar="PATH", default=None, help="外部电路 IR JSON 文件路径（与 --circuit 二选一）")
    s.add_argument("--board", default=None, help="PCB 名称（可选，默认第一块 PCB）")
    s.add_argument("--no-checkpoint", action="store_true", help="写入前不创建 pre_build 检查点")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("evidence", help="自动采集 ERC/PCB DRC/网表对比并写入 D3 证据")
    s.add_argument("--board", default=None, help="板子名称 / UUID / PCB 名称（默认第一块完整板）")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("export", help="导出制造文件、PDF、BOM 摘要与 PCB/原理图渲染图")
    s.add_argument("--board", default=None, help="PCB 名称（可选）")
    s.add_argument("--prefix", default="wishboard", help="导出文件名前缀")
    s.add_argument("--3d", dest="include_3d", action="store_true", help="同时导出 3D STEP（较慢）")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("autoroute", help="按规范调用极速自动布线并量化分级")
    s.add_argument("--board", default=None, help="PCB 名称（可选）")
    s.add_argument("--mode", choices=["keep", "remove"], default="keep", help="keep=保留已有铜，remove=推倒重布")
    s.add_argument("--timeout", type=int, default=180, help="作业超时秒数（默认 180）")
    s.add_argument("--widths", default=None, help='JSON 覆盖默认线宽，如 \'{"signal":10,"power_3v3":16}\'')
    s.add_argument("--no-checkpoint", action="store_true", help="不自动创建 pre_autoroute 检查点")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("measure", help="只读量测当前布线状态（飞线/线长/过孔/线宽/DRC），不改板")
    s.add_argument("--board", default=None, help="PCB 名称（可选）")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("close", help="关闭本次运行打开的 lceda-pro 会话")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)
    s = l_sub.add_parser("layout-check", help="离线检查布局/DFA：重叠、间隙、板框、连接器贴边、丝印避让、走线角度")
    s.add_argument("--pcb", default=None, help="直接指定 .epcb2 文件（省略时从 --run 的工作区查找）")
    s.add_argument("--board", default=None, help="PCB 名称过滤（工作区有多个 PCB 时）")
    s.add_argument("--out", default=None, help="报告 JSON 输出路径（默认写 run 的 artifacts/layout_check.json）")
    s.add_argument("--json", action="store_true", help="打印完整 JSON 报告")
    s.add_argument("--run", default=None)
    s.set_defaults(func=cmd_lceda)

    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # 支持 `wishboard --mcp stdio`
    if "--mcp" in argv:
        idx = argv.index("--mcp")
        transport = argv[idx + 1] if idx + 1 < len(argv) else "stdio"
        if transport == "stdio":
            from .mcp_server import serve_stdio

            serve_stdio(RunStore())
            return 0
        print("当前版本仅支持 `--mcp stdio`；HTTP 模式（远程 / 浏览器端宿主）规划中。", file=sys.stderr)
        return 2

    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None) and not getattr(args, "mcp", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except (RunNotFoundError, CheckpointError, LcedaError, DriverError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())