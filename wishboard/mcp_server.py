"""极简 MCP（Model Context Protocol）stdio 服务器 —— WishBoard 侧车的工具面。

不依赖第三方 SDK：按 MCP stdio 约定，使用换行分隔的 JSON-RPC 2.0 消息。
支持：initialize / notifications/* / ping / tools/list / tools/call。

工具分组：
- drive.*  驾驶层（运行、状态、播报、检查点、回滚、暂停）
- lceda.*  嘉立创 EDA 托管编排（骨架建工程、文档树、D3 自动取证、导出与渲染图、自动布线量化）
- qa.*     质量与交付（报告与 D1–D5 证据检查、记录校验证据、diff、打包导出）
- kb.*     知识库（参考积木、质量规则）
- spec.card BoardSpec 决策卡
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any

from . import __version__
from .checkpoint import CheckpointError, CheckpointManager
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
)
from .kb import list_blocks, load_rules
from .lceda import LcedaError
from .qa import QAError, QAService
from .runstore import RunNotFoundError, RunStore
from .spec import decision_card
from .watchdog import Watchdog

PROTOCOL_VERSION = "2025-06-18"


def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": True}


_RUN = {"type": "string", "description": "运行 ID，省略则使用当前运行"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "drive.start",
        "description": "新建一次运行（托管一次硬件设计任务）。返回 run_id 与状态。",
        "inputSchema": _schema({
            "title": {"type": "string", "description": "任务短标题"},
            "wish": {"type": "string", "description": "用户的一句话愿望"},
            "workspace": {"type": "string", "description": "工程工作目录（可选，默认为 .wishboard/work/<run_id>）"},
        }),
    },
    {
        "name": "drive.status",
        "description": "查看运行当前状态（阶段、检查点、是否暂停、定级）。",
        "inputSchema": _schema({"run_id": _RUN}),
    },
    {
        "name": "drive.narrate",
        "description": "向旁观时间线推送一条动作字幕（把当前动作翻译成人话）。",
        "inputSchema": _schema({
            "run_id": _RUN,
            "message": {"type": "string", "description": "要播报的内容"},
            "stage": {"type": "string", "description": "可选，同时切换当前阶段"},
            "kind": {"type": "string", "description": "事件类型，默认 narrate", "default": "narrate"},
            "ok": {"type": "boolean"},
        }, ["message"]),
    },
    {
        "name": "drive.checkpoint",
        "description": "为当前工作区打里程碑检查点快照（可回滚）。",
        "inputSchema": _schema({
            "run_id": _RUN,
            "label": {"type": "string", "description": "里程碑名称，如 schematic_built / routed / exported"},
            "note": {"type": "string"},
        }, ["label"]),
    },
    {
        "name": "drive.rollback",
        "description": "回滚工作区到指定检查点（省略则回到最新检查点）。",
        "inputSchema": _schema({"run_id": _RUN, "checkpoint": {"type": "string", "description": "检查点名称/序号/前缀"}}),
    },
    {
        "name": "drive.pause",
        "description": "暂停或继续托管运行（写入暂停标记，供驾驶舱与 AI 检查）。",
        "inputSchema": _schema({"run_id": _RUN, "paused": {"type": "boolean", "default": True}}),
    },
    {
        "name": "drive.set_grade",
        "description": "设置可行性定级：A 可下单 / B 需人工 / C 不可行。",
        "inputSchema": _schema({"run_id": _RUN, "grade": {"type": "string", "enum": ["A", "B", "C"]}}, ["grade"]),
    },
    {
        "name": "qa.verify",
        "description": "执行看门狗检查与 QA 报告生成（Q1–Q6 + D1–D5 证据检查），返回结论、下单就绪判定与报告 Markdown。",
        "inputSchema": _schema({"run_id": _RUN}),
    },
    {
        "name": "qa.record",
        "description": "记录校验证据（ERC/DRC/网表比对/板级核对/BOM/实板点亮）到本次运行的 verification.json，深合并到已有证据；D1–D5 依据这些证据判定。",
        "inputSchema": _schema({
            "run_id": _RUN,
            "evidence": {
                "type": "object",
                "description": "证据对象，如 {\"erc\":{\"errors\":0},\"drc\":{\"errors\":0},\"netlist\":{\"sch_nets\":24,\"pcb_nets\":24,\"mismatches\":0}}",
            },
        }, ["evidence"]),
    },
    {
        "name": "qa.diff",
        "description": "比较两个检查点之间的文件变化（新增/删除/修改）。",
        "inputSchema": _schema({"run_id": _RUN, "a": {"type": "string"}, "b": {"type": "string"}}, ["a", "b"]),
    },
    {
        "name": "qa.export",
        "description": "打包交付物：artifacts + 报告 + spec + 截图 → 目录与 zip。",
        "inputSchema": _schema({"run_id": _RUN}),
    },
    {
        "name": "kb.blocks",
        "description": "列出参考工法库（功能积木 / 布局积木）条目及其验证状态。",
        "inputSchema": _schema({"kind": {"type": "string", "enum": ["functional", "layout"]}}),
    },
    {
        "name": "kb.rules",
        "description": "列出板级质量与检查规则。",
        "inputSchema": _schema({}),
    },
    {
        "name": "lceda.init",
        "description": "在本次运行工作区生成/复用最小 .eprj3 骨架工程，用 lceda-pro 打开 headless 会话并等待工程树就绪；会话 ID 记入运行状态。",
        "inputSchema": _schema({
            "run_id": _RUN,
            "name": {"type": "string", "description": "工程名（默认 WishBoard）"},
        }),
    },
    {
        "name": "lceda.build",
        "description": "在空骨架工程上按结构化 IR 自动写原理图（显式网络名导线 + 电源符号）、从原理图导入 PCB、建板框并布局；写前先 validate_ir，写后用全引脚去向强校验、ERC 与原理图/PCB 网表逐项对账，失败即报错。可传 `ir` 对象画自定义电路（与 `circuit` 二选一；IR schema 见 `wishboard/circuit.py` 与 `minimal_blinky` 示例），缺省走内置 `minimal_blinky`。",
        "inputSchema": _schema({
            "run_id": _RUN,
            "circuit": {"type": "string", "enum": ["minimal_blinky"], "description": "内置电路（与 ir 二选一；都不传时默认 minimal_blinky）"},
            "ir": {"type": "object", "description": "外部电路 IR 对象（与 circuit 二选一）。fields: version=1, id/title/description, board.outline_mil（矩形 {x,y,width,height,radius?,line_width?} 或任意多边形 {points:[[x,y],...],line_width?}，世界坐标 mil、Y 向上）, components[]（designator/supplier_part/library_name/schematic/placement/attr_positions）, nets{}, schematic{sheet,blocks,texts,no_connects,wires,power_flags}；先按 wishboard.circuit.validate_ir 规则自检。"},
            "board": {"type": "string", "description": "PCB 名称（可选，默认第一块 PCB）"},
            "checkpoint": {"type": "boolean", "default": True, "description": "写入前是否创建 pre_build 检查点"},
        }),
    },
    {
        "name": "lceda.tree",
        "description": "读取当前工程文档树：板子、原理图、图页与 PCB 的 UUID/名称，供激活文档与取证选板。",
        "inputSchema": _schema({"run_id": _RUN}),
    },
    {
        "name": "lceda.evidence",
        "description": "自动采集 D3 证据：激活原理图页跑 ERC（verbose 过滤 fatalError/error）、激活 PCB 跑 DRC（checkDetailed 优先）、取 Protel2 网表做原理图↔PCB 对比，并写入 verification.json。",
        "inputSchema": _schema({
            "run_id": _RUN,
            "board": {"type": "string", "description": "板子名称 / UUID / PCB 名称，缺省选第一块完整板"},
        }),
    },
    {
        "name": "lceda.export",
        "description": "无对话框导出 Gerber/BOM/坐标/网表/PDF/STEP（可选）与 PCB、原理图 PNG 渲染图到 artifacts/，PNG 同步到 screenshots/ 供智能体与旁观者目视检查；解析 BOM 摘要。",
        "inputSchema": _schema({
            "run_id": _RUN,
            "board": {"type": "string", "description": "PCB 名称（可选）"},
            "prefix": {"type": "string", "default": "wishboard"},
            "include_3d": {"type": "boolean", "default": False, "description": "同时导出 3D STEP（较慢）"},
        }),
    },
    {
        "name": "lceda.autoroute",
        "description": "按规范调用极速自动布线：创建 pre_autoroute 检查点（默认）、作业轮询/取消、量测飞线/DRC/线长/过孔并分级 pass/partial/failed，保存 autoroute.json 与渲染图。",
        "inputSchema": _schema({
            "run_id": _RUN,
            "board": {"type": "string", "description": "PCB 名称（可选）"},
            "mode": {"type": "string", "enum": ["keep", "remove"], "default": "keep"},
            "timeout_s": {"type": "integer", "default": 180},
            "widths": {"type": "object", "description": "覆盖默认线宽 mil：power_5v/power_3v3/gnd/signal"},
            "checkpoint": {"type": "boolean", "default": True},
        }),
    },
    {
        "name": "lceda.close",
        "description": "关闭本次运行打开的 lceda-pro 会话（不会关闭用户自己打开的会话）。",
        "inputSchema": _schema({"run_id": _RUN}),
    },
    {
        "name": "spec.card",
        "description": "根据当前 BoardSpec 计算充分性并生成决策卡（缺失的 A 类必答字段与选项）。",
        "inputSchema": _schema({"spec": {"type": "object", "description": "BoardSpec 对象（fields/answers）"}}, ["spec"]),
    },
]


class WishBoardMCP:
    def __init__(self, store: RunStore | None = None):
        self.store = store or RunStore()
        self.ckpt = CheckpointManager(self.store)
        self.qa = QAService(self.store)
        self.watchdog = Watchdog(self.store)

    # ------------------------------------------------------------------ 工具分发
    def call_tool(self, name: str, args: dict[str, Any] | None) -> dict:
        args = args or {}
        rid = args.get("run_id")
        if name == "drive.start":
            return self.store.new_run(title=args.get("title") or "untitled", wish=args.get("wish") or "",
                                      workspace=args.get("workspace"))
        if name == "drive.status":
            state = self.store.load_state(rid)
            return {
                "state": state,
                "event_count": len(self.store.read_events(state["id"])),
            }
        if name == "drive.narrate":
            if args.get("stage"):
                self.store.set_stage(rid, args["stage"])
            event = self.store.append_event(rid, kind=args.get("kind") or "narrate",
                                            message=args.get("message") or "", ok=args.get("ok"))
            return event
        if name == "drive.checkpoint":
            return self.ckpt.create(rid, label=args.get("label") or "milestone", note=args.get("note") or "")
        if name == "drive.rollback":
            close_tracked_session(self.store, rid)
            return self.ckpt.rollback(rid, checkpoint=args.get("checkpoint"))
        if name == "drive.pause":
            return self.store.set_paused(rid, paused=bool(args.get("paused", True)))
        if name == "drive.set_grade":
            grade = str(args.get("grade", "")).upper()
            if grade not in {"A", "B", "C"}:
                raise ValueError("grade 必须是 A / B / C")
            return self.store.set_grade(rid, grade)
        if name == "qa.verify":
            r = self.watchdog.check(rid)
            report = self.qa.report(rid)
            return {"watchdog": r, "report": {k: v for k, v in report.items() if k != "markdown"}, "markdown": report["markdown"]}
        if name == "qa.record":
            evidence = args.get("evidence")
            if not isinstance(evidence, dict):
                raise ValueError("evidence 必须是 JSON 对象")
            return self.qa.record(evidence, rid)
        if name == "qa.diff":
            return self.qa.diff(rid, args.get("a"), args.get("b"))
        if name == "qa.export":
            return self.qa.export(rid)
        if name == "kb.blocks":
            return {"blocks": list_blocks(args.get("kind"))}
        if name == "kb.rules":
            return load_rules()
        if name == "lceda.init":
            return run_init(self.store, rid, name=args.get("name"))
        if name == "lceda.build":
            circuit = args.get("circuit")
            ir = args.get("ir")
            if ir is not None and circuit:
                raise ValueError("circuit 与 ir 只能二选一")
            return run_build(
                self.store, rid,
                circuit=str(circuit) if circuit else None,
                ir=ir,
                board=args.get("board"),
                checkpoint=bool(args.get("checkpoint", True)),
            )
        if name == "lceda.tree":
            state = self.store.load_state(rid)
            sid = state.get("session_id")
            if not sid:
                raise DriverError("当前运行尚未打开 lceda-pro 会话，请先调用 lceda.init")
            return LcedaDriver().wait_project_ready(str(sid), settle_ms=0, wait_ms=8000)
        if name == "lceda.evidence":
            return run_evidence(self.store, rid, board=args.get("board"))
        if name == "lceda.export":
            return run_export(
                self.store, rid, board=args.get("board"),
                prefix=str(args.get("prefix") or "wishboard"),
                include_3d=bool(args.get("include_3d", False)),
            )
        if name == "lceda.autoroute":
            widths = args.get("widths")
            if widths is not None and not isinstance(widths, dict):
                raise ValueError("widths 必须是对象")
            return run_autoroute(
                self.store, rid, board=args.get("board"),
                mode=str(args.get("mode") or "keep"),
                timeout_s=int(args.get("timeout_s") or 180),
                widths=widths,
                checkpoint=bool(args.get("checkpoint", True)),
            )
        if name == "lceda.close":
            return run_close(self.store, rid)
        if name == "spec.card":
            spec = args.get("spec")
            if not isinstance(spec, dict):
                raise ValueError("spec 必须是对象")
            return decision_card(spec)
        raise KeyError(f"未知工具：{name}")

    # ------------------------------------------------------------------ JSON-RPC
    def handle(self, msg: dict) -> dict | None:
        method = msg.get("method")
        msg_id = msg.get("id")
        is_notification = "id" not in msg or msg_id is None

        if method == "initialize":
            result = {
                "protocolVersion": (msg.get("params") or {}).get("protocolVersion") or PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "wishboard", "version": __version__},
            }
            return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": result}
        if method == "ping":
            return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": {}}
        if method in ("notifications/initialized", "initialized") or (method or "").startswith("notifications/"):
            return None
        if method == "tools/list":
            return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
        if method == "tools/call":
            params = msg.get("params") or {}
            name = params.get("name", "")
            try:
                data = self.call_tool(name, params.get("arguments") or {})
                result = {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}],
                    "isError": False,
                }
            except (RunNotFoundError, CheckpointError, QAError, KeyError, ValueError, TypeError, DriverError, LcedaError) as exc:
                result = {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}
            except Exception as exc:  # noqa: BLE001
                result = {"content": [{"type": "text", "text": f"内部错误: {exc}\n{traceback.format_exc(limit=3)}"}], "isError": True}
            return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": result}
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def serve_stdio(self, stdin=None, stdout=None) -> None:
        fin = stdin or sys.stdin
        fout = stdout or sys.stdout
        for line in fin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            else:
                resp = self.handle(msg)
            if resp is not None:
                fout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                fout.flush()


def serve_stdio(store: RunStore | None = None) -> None:
    WishBoardMCP(store).serve_stdio()