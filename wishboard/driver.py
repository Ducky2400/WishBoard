"""嘉立创 EDA 专业版托管编排驱动（编排驱动层）。

本模块把实测验证过的调用顺序固化成可复用的高层操作，避免每次靠模型即兴拼 JS：

- 工作区骨架建工程（最小 `.eprj3`，不写全局工程目录；`open --path` 打开）
- 工程就绪与文档树读取（`waitForReady` + 首开骨架重开一次刷新工程树）
- 画布激活（`openDocument` + `waitForDocumentReady`）
- 原理图 ERC / PCB DRC 详细结果解析（`checkDetailed` 优先，verbose 兼容）
- Protel2 网表解析与原理图↔PCB 对比（自动产出 D3 证据）
- 制造文件 + 渲染图/PDF 导出（`saveFileToFileSystem`，不弹保存框）
- 自动布线标准调用、作业轮询/取消、结果量化与分级
- BOM（UTF-16LE TSV）解析摘要

所有签名与行为均以本机 4.1.128 实测为准，运行时仍可用 `lceda-pro doc api` 复核。
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .checkpoint import CheckpointError, CheckpointManager
from .circuit import CircuitError, expected_pin_net_map, minimal_blinky_ir, require_valid, validate_ir
from .lceda import Envelope, LcedaClient, LcedaError
from .runstore import RunStore, utc_now


class DriverError(RuntimeError):
    """编排驱动无法完成预期业务操作时抛出。"""


# 自动布线默认线宽（mil，1oz 铜保守值）；可从规范/规格覆盖。
DEFAULT_AUTOROUTE_WIDTHS = {
    "power_5v": 24,   # ≈0.6mm：5V / VBUS 主干
    "power_3v3": 16,  # ≈0.4mm：3V3 / VCC / VDD 主干
    "gnd": 16,        # 未铺铜时 GND 走线；整板铺铜时应在规范里说明
    "signal": 10,     # ≈0.25mm：普通信号
}


# --------------------------------------------------------------------------- 纯函数：骨架 / 解析 / 判定
def _clean_project_name(name: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (name or "").strip()).strip(" .")
    return s[:64] or "WishBoard"


def skeleton_index(name: str, description: str = "") -> dict:
    """返回可被 `lceda-pro open --path` 打开并自动初始化的最小 `.eprj3` 索引。"""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {
        "name": name,
        "owner_uuid": "",
        "creator_uuid": "",
        "created_at": ts,
        "updated_at": ts,
        "modifier_uuid": "",
        "content": description or "",
        "archive": False,
        "cbb_project": 0,
        "thumb": "",
        "ticket": 1,
        "g_ticket": 1,
        "boards": [],
        "block_symbol_attrs_groups": {},
        "default_sheet": "",
        "branch_uuid": "",
        "pcb_count": 0,
        "format": "folder",
    }


def scaffold_project(workspace: str | Path, name: str | None = None, description: str = "") -> Path:
    """在运行工作区内写一个最小 `.eprj3` 骨架，返回 `.eprj3` 绝对路径。

    不覆盖已存在的工程文件（幂等，便于回滚后重新打开同一工程）。
    """
    ws = Path(workspace).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    proj_name = _clean_project_name(name or "WishBoard")
    proj_dir = ws / proj_name
    proj_dir.mkdir(parents=True, exist_ok=True)
    index = proj_dir / f"{proj_name}.eprj3"
    if not index.exists():
        index.write_text(json.dumps(skeleton_index(proj_name, description), ensure_ascii=False, indent=2), encoding="utf-8")
    return index


def parse_protel2(text: str) -> dict[str, set[str]]:
    """解析 Protel2 文本网表为 {网络名: {位号-引脚, ...}}。

    - 只读取组件块 `[ ... ]` 之后的网络块 `( 网络名 / 引脚列表 )`；
    - 每个引脚行只取第一个空白分隔 token（形如 `R1-2`），忽略后面的封装/引脚类型；
    - 网络名大小写与空白按原文规范化（strip），便于原理图↔PCB 直接比较。
    """
    nets: dict[str, set[str]] = {}
    if not text:
        return nets
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_component = False
    in_net = False
    current_net: str | None = None
    current_pins: set[str] = set()

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if not in_net:
            if line == "[":
                in_component = True
                continue
            if line == "]":
                in_component = False
                continue
            if line == "(" and not in_component:
                in_net = True
                current_net = None
                current_pins = set()
            continue
        # 在网络块内部
        if line == ")":
            if current_net:
                nets.setdefault(current_net, set()).update(current_pins)
            in_net = False
            current_net = None
            current_pins = set()
            continue
        if current_net is None:
            current_net = line
            continue
        token = line.split()[0]
        if re.match(r"^[^\s]+-[^-]+$", token):
            current_pins.add(token)
    return nets


def merge_netlists(*netlists: Mapping[str, Any]) -> dict[str, set[str]]:
    merged: dict[str, set[str]] = {}
    for nets in netlists:
        for name, pins in (nets or {}).items():
            merged.setdefault(str(name), set()).update(str(p) for p in (pins or []))
    return merged


def compare_netlists(sch: Mapping[str, Any], pcb: Mapping[str, Any]) -> dict:
    """比较原理图与 PCB 网表（按网络名 + 引脚集合）。mismatches 为有差异的网络数。"""
    s_keys, p_keys = set(sch), set(pcb)
    only_sch = sorted(s_keys - p_keys)
    only_pcb = sorted(p_keys - s_keys)
    differing = sorted(k for k in (s_keys & p_keys) if set(sch[k]) != set(pcb[k]))
    return {
        "sch_nets": len(sch),
        "pcb_nets": len(pcb),
        "mismatches": len(only_sch) + len(only_pcb) + len(differing),
        "only_sch": only_sch,
        "only_pcb": only_pcb,
        "differing": differing,
    }


def parse_sch_drc(violations: Any) -> dict:
    """按 `ISCH_DrcError.type` 过滤统计原理图 ERC：fatalError/error 计错，warn 单列。"""
    if violations is None:
        violations = []
    if not isinstance(violations, list):
        raise DriverError(f"原理图 ERC 返回格式异常（期望数组）：{type(violations).__name__}")
    fatal = errors = warnings = 0
    by_rule: dict[str, int] = {}
    items: list[dict] = []
    for v in violations:
        if isinstance(v, dict):
            typ = str(v.get("type") or "error")
            rule = str(v.get("rule") or "UNKNOWN")
            by_rule[rule] = by_rule.get(rule, 0) + 1
            if typ.lower().startswith("warn"):
                warnings += 1
            elif typ.lower().startswith("fatal"):
                fatal += 1
                errors += 1
            else:
                errors += 1
            if len(items) < 30:
                items.append({"type": typ, "rule": rule, "net": v.get("net")})
        else:
            errors += 1
            by_rule["UNKNOWN"] = by_rule.get("UNKNOWN", 0) + 1
            if len(items) < 30:
                items.append({"type": "error", "rule": "UNKNOWN", "detail": str(v)[:200]})
    return {
        "errors": errors,
        "warnings": warnings,
        "fatal_errors": fatal,
        "by_rule": by_rule,
        "items": items,
        "strict_passed": errors == 0 and warnings == 0,
    }


def _count_drc_tree(node: Any) -> int:
    """递归统计 PCB verbose DRC 分组树中的违规条目数。"""
    if node is None:
        return 0
    if isinstance(node, (list, tuple)):
        return sum(_count_drc_tree(x) for x in node)
    if isinstance(node, dict):
        for key in ("violations", "children", "items", "errors", "list", "details", "data"):
            if isinstance(node.get(key), (list, tuple)):
                return _count_drc_tree(node[key])
        return 1
    return 1


def _as_int(v: Any, default: int = 0) -> int:
    if isinstance(v, bool):
        return default
    if isinstance(v, (int, float)):
        return int(v)
    try:
        return int(str(v))
    except (TypeError, ValueError):
        return default


def parse_pcb_drc_result(raw: Any, mode: str = "detailed", drc_error: str | None = None) -> dict:
    """把 `checkDetailed` 结果或 verbose 分组树统一成 D3 证据口径。"""
    if mode == "verbose":
        if not isinstance(raw, list):
            raise DriverError(f"PCB DRC verbose 返回格式异常（期望数组）：{type(raw).__name__}")
        groups: list[dict] = []
        total = 0
        for entry in raw:
            if isinstance(entry, dict):
                name = str(entry.get("name") or entry.get("ruleName") or entry.get("type") or "violation")
            elif isinstance(entry, (list, tuple)):
                name = "group"
            else:
                name = str(entry)[:80]
            cnt = _count_drc_tree(entry)
            if cnt > 0:
                groups.append({"name": name, "count": cnt})
                total += cnt
        return {
            "errors": total,
            "warnings": 0,
            "passed": total == 0,
            "state": "passed" if total == 0 else "failed",
            "incomplete": False,
            "failed_items": 0,
            "groups": groups,
            "sample": [str(x)[:200] for x in raw[:5]],
            "source": "lceda-pro:pcb_Drc.check(true,false,true)",
        }

    if not isinstance(raw, dict):
        # checkDetailed 抛错且拿不到最近结果：不能当作通过
        return {
            "errors": 1,
            "warnings": 0,
            "passed": False,
            "state": "incomplete",
            "incomplete": True,
            "failed_items": 1,
            "groups": [],
            "sample": [],
            "error": drc_error or "DRC 无结果",
            "source": "lceda-pro:pcb_Drc.checkDetailed",
        }

    state = str(raw.get("state") or ("incomplete" if drc_error else "failed"))
    total = max(0, _as_int(raw.get("totalCount"), 0))
    failed_items = max(0, _as_int(raw.get("failedItems"), 0))
    incomplete = bool(failed_items > 0 or state == "incomplete" or mode == "detailed_error" or drc_error)
    errors = max(total, failed_items)
    if (state in {"failed", "incomplete"} or mode == "detailed_error") and errors == 0:
        errors = 1
    passed = state == "passed" and total == 0 and failed_items == 0 and not incomplete and not drc_error
    groups = []
    for g in raw.get("groups") or []:
        if isinstance(g, dict):
            cnt = _as_int(g.get("count"), 0)
            if cnt > 0:
                groups.append({"name": str(g.get("name") or ""), "count": cnt})
    violations = raw.get("violations") if isinstance(raw.get("violations"), list) else []
    sample = []
    for v in violations[:8]:
        if isinstance(v, dict):
            sample.append({k: v.get(k) for k in ("ruleName", "errorType", "explanation", "layerIds", "position") if k in v})
        else:
            sample.append(str(v)[:200])
    out = {
        "errors": errors,
        "warnings": 0,
        "passed": passed,
        "state": state,
        "incomplete": incomplete,
        "failed_items": failed_items,
        "groups": groups,
        "sample": sample,
        "source": "lceda-pro:pcb_Drc.checkDetailed({includeGroups:true})" if mode != "verbose" else "lceda-pro:pcb_Drc.check(true,false,true)",
    }
    if drc_error:
        out["error"] = drc_error
    return out


def decode_bom_bytes(data: bytes) -> str:
    """BOM/坐标文件为 UTF-16LE（带 FF FE BOM）制表符文本；兼容 UTF-8 兜底。"""
    if data.startswith(b"\xff\xfe"):
        return data.decode("utf-16")
    if data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_bom_text(text: str) -> dict:
    lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
    if not lines:
        return {"columns": [], "row_count": 0, "total_quantity": 0, "missing_supplier_part": [],
                "supplier_parts": [], "lines": []}
    header = [h.strip() for h in lines[0].split("\t")]
    lower = [h.lower() for h in header]

    def col(*names: str) -> int | None:
        for n in names:
            if n.lower() in lower:
                return lower.index(n.lower())
        return None

    idx = {
        "designator": col("Designator", "位号"),
        "quantity": col("Quantity", "数量"),
        "comment": col("Comment", "Value", "Name"),
        "footprint": col("Footprint", "封装"),
        "manufacturer_part": col("Manufacturer Part"),
        "supplier_part": col("Supplier Part", "LCSC Part"),
        "supplier": col("Supplier"),
    }
    rows: list[dict] = []
    total_qty = 0
    missing: list[str] = []
    parts: list[str] = []
    for ln in lines[1:]:
        cols = [c.strip() for c in ln.split("\t")]
        if len(cols) == 1 and cols[0].strip('"') == "":
            continue

        def get(key: str) -> str:
            i = idx[key]
            return cols[i] if i is not None and i < len(cols) else ""

        qty_raw = get("quantity")
        try:
            qty = int(float(qty_raw)) if qty_raw else 0
        except ValueError:
            qty = 0
        total_qty += qty
        sp = get("supplier_part")
        if not sp:
            missing.append(get("designator") or "?")
        elif sp not in parts:
            parts.append(sp)
        rows.append({
            "designator": get("designator"),
            "quantity": qty,
            "comment": get("comment"),
            "footprint": get("footprint"),
            "manufacturer_part": get("manufacturer_part"),
            "supplier_part": sp,
            "supplier": get("supplier"),
        })
    return {
        "columns": header,
        "row_count": len(rows),
        "total_quantity": total_qty,
        "missing_supplier_part": missing,
        "supplier_parts": parts,
        "lines": rows[:200],
    }


def parse_bom_file(path: str | Path) -> dict:
    return parse_bom_text(decode_bom_bytes(Path(path).read_bytes()))


def summarize_measure(raw: dict) -> dict:
    """把一次 PCB 实测（autoroute 的 before/after）压缩成可读摘要。"""
    rat = raw.get("ratlines") or {}
    nets = raw.get("nets")
    net_list = nets if isinstance(nets, list) else []
    return {
        "ratlines": _as_int(rat.get("total"), len(rat.get("nets") or [])) if isinstance(rat, dict) else 0,
        "ratline_nets": list(rat.get("nets") or [])[:20] if isinstance(rat, dict) else [],
        "nets": len(net_list) if nets is not None else None,
        "routed_nets": sum(1 for n in net_list if isinstance(n, dict) and float(n.get("length") or 0) > 0),
        "zero_length_nets": [n.get("net") for n in net_list if isinstance(n, dict) and float(n.get("length") or 0) <= 0][:20],
        "total_length_mil": round(sum(float(n.get("length") or 0) for n in net_list), 2) if nets is not None else None,
        "vias": raw.get("vias"),
        "tracks": raw.get("tracks"),
    }


def classify_autoroute(raw: dict, widths: dict | None = None) -> dict:
    """将 autoroute 原始结果分级为 pass / partial / failed 并给出原因。"""
    job = raw.get("job") or {}
    state = job.get("state")
    timed_out = bool(job.get("timed_out"))
    err = job.get("error")
    before = summarize_measure(raw.get("before") or {})
    after = summarize_measure(raw.get("after") or {})

    drc_raw = raw.get("drc") if isinstance(raw.get("drc"), dict) else {}
    drc_mode = str(drc_raw.get("mode") or "detailed")
    drc_err = drc_raw.get("error") if drc_mode in {"detailed_error", "error"} else None
    if drc_mode == "verbose":
        drc = parse_pcb_drc_result(drc_raw.get("result"), mode="verbose")
    else:
        drc = parse_pcb_drc_result(drc_raw, mode=drc_mode if drc_mode in {"detailed", "detailed_error"} else "detailed", drc_error=drc_err)

    completed = state == "completed" and not timed_out
    reasons: list[str] = []
    if not completed:
        detail = f": {err}" if err else ""
        reasons.append(f"作业未正常完成（state={state}{'，超时' if timed_out else ''}）{detail}")
    if not drc.get("passed"):
        reasons.append(f"PCB DRC 未通过（errors={drc.get('errors')}, state={drc.get('state')}, incomplete={drc.get('incomplete')}）")
    if after["ratlines"] != 0:
        reasons.append(f"仍有 {after['ratlines']} 条飞线未布通")
    if after["nets"] is None:
        reasons.append("无法读取 PCB 网络长度")
    elif after["nets"] == 0:
        reasons.append("PCB 网络数为 0（布局/网表可能未导入）")

    if completed and drc.get("passed") and after["ratlines"] == 0 and (after["nets"] or 0) > 0:
        status = "pass"
    elif completed:
        status = "partial"
    else:
        status = "failed"

    screenshot = raw.get("screenshot") if isinstance(raw.get("screenshot"), dict) else {}
    shot_path = screenshot.get("path") if screenshot.get("saved") else None
    log_raw = raw.get("log") if isinstance(raw.get("log"), dict) else {}
    tail = []
    for entry in (log_raw.get("tail") or [])[-5:]:
        if isinstance(entry, dict):
            tail.append(entry.get("message") or json.dumps(entry, ensure_ascii=False))
        else:
            tail.append(str(entry))
    return {
        "version": 1,
        "status": status,
        "reasons": reasons,
        "recorded_at": utc_now(),
        "pcb": raw.get("pcb"),
        "job": {
            "jobId": job.get("jobId"),
            "state": state,
            "progress": job.get("progress"),
            "error": err,
            "partial": job.get("partial"),
            "elapsed_ms": job.get("elapsed_ms"),
            "timed_out": timed_out,
            "timeline": (job.get("timeline") or [])[:40],
        },
        "drc": drc,
        "before": before,
        "after": after,
        "log_tail": tail,
        "widths_mil": copy.deepcopy(widths or {}),
        "screenshot": shot_path,
    }


# --------------------------------------------------------------------------- JS 片段
_JS_PROJECT_TREE = r"""
await new Promise(r => setTimeout(r, __SETTLE_MS__));
const safe = async (fn, fallback) => {
  try { const v = await fn(); return (v === undefined || v === null) ? fallback : v; } catch (e) { return fallback; }
};
let ready = false;
try { ready = await eda.dmt_Project.waitForReady(undefined, __WAIT_MS__); } catch (e) {}
const info = await safe(() => eda.dmt_Project.getCurrentProjectInfo(), null);
const boards = await safe(() => eda.dmt_Board.getAllBoardsInfo(), []);
const schs = await safe(() => eda.dmt_Schematic.getAllSchematicsInfo(), []);
const pcbs = await safe(() => eda.dmt_Pcb.getAllPcbsInfo(), []);
const pages = await safe(() => eda.dmt_Schematic.getAllSchematicPagesInfo(), []);
const normBoard = b => ({
  name: b && b.name, uuid: b && b.uuid,
  schematic: b && b.schematic ? {
    name: b.schematic.name, uuid: b.schematic.uuid,
    pages: (b.schematic.page || []).map(p => ({ name: p.name, uuid: p.uuid }))
  } : null,
  pcb: b && b.pcb ? { name: b.pcb.name, uuid: b.pcb.uuid } : null
});
const normSch = s => ({
  name: s && s.name, uuid: s && s.uuid,
  pages: ((s && s.page) || []).map(p => ({ name: p.name, uuid: p.uuid }))
});
return {
  ok: true,
  ready: !!ready,
  info: info ? { uuid: info.uuid, friendlyName: info.friendlyName, name: info.name, description: info.description } : null,
  boards: Array.isArray(boards) ? boards.map(normBoard) : [],
  schematics: Array.isArray(schs) ? schs.map(normSch) : [],
  pcbs: Array.isArray(pcbs) ? pcbs.map(p => ({ name: p.name, uuid: p.uuid })) : [],
  pages: Array.isArray(pages) ? pages.map(p => ({ name: p.name, uuid: p.uuid, schematicUuid: p.parentSchematicUuid })) : []
};
"""

_JS_ACTIVATE_DOC = r"""
const tabId = await eda.dmt_EditorControl.openDocument(__UUID__);
if (!tabId) return { ok: false, error: "openDocument 返回空（documentUuid 无效或文档未加载）" };
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, __READY_MS__);
return { ok: !!ready, tabId, ready: !!ready, error: ready ? null : "waitForDocumentReady 超时" };
"""

_JS_CREATE_BOARD = r"""
let name = null;
try { name = await eda.dmt_Board.createBoard(); } catch (e) { return { ok: false, error: String(e) }; }
await new Promise(r => setTimeout(r, 800));
let ready = false;
try { ready = await eda.dmt_Project.waitForReady(undefined, 15000); } catch (e) {}
return { ok: !!name, name: name || null, ready: !!ready };
"""

_JS_SCH_ANALYZE = r"""
const tabId = await eda.dmt_EditorControl.openDocument(__PAGE_UUID__);
if (!tabId) return { ok: false, error: "openDocument 返回空（原理图图页 UUID 无效）" };
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, __READY_MS__);
if (!ready) return { ok: false, error: "waitForDocumentReady 超时（原理图图页）" };
let consistent = null;
try { consistent = await eda.sch_Document.waitForAllDocsConsistent(); } catch (e) { return { ok: false, error: "waitForAllDocsConsistent 失败: " + String(e) }; }
if (!consistent || !consistent.ok || consistent.timeout) return { ok: false, error: "waitForAllDocsConsistent 未通过", consistent };
let violations = null;
try { violations = await eda.sch_Drc.check(true, false, true); } catch (e) { return { ok: false, error: "SCH_Drc.check 失败: " + String(e) }; }
if (!Array.isArray(violations)) return { ok: false, error: "SCH_Drc.check verbose 返回非数组" };
let netlist = "";
if (__INCLUDE_NET__) {
  try {
    netlist = await eda.sch_Netlist.getNetlist('Protel2');
  } catch (e) {
    return { ok: false, error: "原理图网表获取失败: " + String(e) };
  }
}
return { ok: true, tabId, consistent, violations, netlist };
"""

_JS_PCB_ANALYZE = r"""
const tabId = await eda.dmt_EditorControl.openDocument(__PCB_UUID__);
if (!tabId) return { ok: false, error: "openDocument 返回空（PCB UUID 无效）" };
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, __READY_MS__);
if (!ready) return { ok: false, error: "waitForDocumentReady 超时（PCB）" };
await new Promise(r => setTimeout(r, __SETTLE_MS__));
let mode = "detailed";
let rawDrc = null;
let drcError = null;
if (eda.pcb_Drc && typeof eda.pcb_Drc.checkDetailed === "function") {
  try {
    rawDrc = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
  } catch (e) {
    drcError = String(e);
    try { rawDrc = await eda.pcb_Drc.getDrcResult(); } catch (e2) { rawDrc = null; }
    if (rawDrc) {
      mode = "detailed_error";
    } else {
      mode = "verbose";
      try { rawDrc = await eda.pcb_Drc.check(true, false, true); } catch (e3) {
        return { ok: false, error: "PCB DRC 失败: " + drcError + " / " + String(e3) };
      }
    }
  }
} else {
  mode = "verbose";
  try { rawDrc = await eda.pcb_Drc.check(true, false, true); } catch (e) {
    return { ok: false, error: "PCB DRC 失败: " + String(e) };
  }
}
let netlist = "";
if (__INCLUDE_NET__) {
  try { netlist = await eda.pcb_Net.getNetlist('Protel2'); } catch (e) {
    return { ok: false, error: "PCB 网表获取失败: " + String(e) };
  }
}
return { ok: true, tabId, mode, drc: rawDrc, drcError, netlist };
"""

_JS_EXPORT = r"""
const outDir = __OUT_DIR__;
const prefix = __PREFIX__;
const res = {};
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const pcbName = __PCB_NAME__;
const target = pcbName ? pcbs.find(p => p.name === pcbName) : pcbs[0];
if (!target) return { ok: false, error: "工程里没有可导出的 PCB" };
const tabId = await eda.dmt_EditorControl.openDocument(target.uuid);
if (!tabId) return { ok: false, error: "打开 PCB 失败" };
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000);
if (!ready) return { ok: false, error: "PCB 未就绪" };
await new Promise(r => setTimeout(r, 800));
const save = async (key, file, fileName) => {
  if (!file) { res[key] = { saved: false, error: "接口返回空" }; return; }
  const path = outDir + "/" + fileName;
  try {
    const ok = await eda.sys_FileSystem.saveFileToFileSystem(path, file);
    res[key] = { saved: !!ok, path, original: file.name || null, size: file.size || 0, type: file.type || "" };
  } catch (e) { res[key] = { saved: false, error: String(e), path }; }
};
try { await save("gerber", await eda.pcb_ManufactureData.getGerberFile(prefix + "_gerber"), "gerber.zip"); } catch (e) { res.gerber = { saved: false, error: String(e) }; }
try { await save("bom", await eda.pcb_ManufactureData.getBomFile(prefix + "_bom", "csv"), "bom.csv"); } catch (e) { res.bom = { saved: false, error: String(e) }; }
try { await save("pick_and_place", await eda.pcb_ManufactureData.getPickAndPlaceFile(prefix + "_pnp", "csv", "mm"), "pick_and_place.csv"); } catch (e) { res.pick_and_place = { saved: false, error: String(e) }; }
try { await save("pcb_netlist", await eda.pcb_ManufactureData.getNetlistFile(prefix + "_pcb_net", "Protel2"), "pcb_netlist.net"); } catch (e) { res.pcb_netlist = { saved: false, error: String(e) }; }
try { await save("pcb_pdf", await eda.pcb_ManufactureData.getPdfFile(prefix + "_pcb_doc"), "pcb_doc.pdf"); } catch (e) { res.pcb_pdf = { saved: false, error: String(e) }; }
if (__INCLUDE_3D__) {
  try { await save("pcb_3d", await eda.pcb_ManufactureData.get3DFile(prefix + "_3d", "step", ["Component Model"], "Outfit", true), "pcb_3d.step"); } catch (e) { res.pcb_3d = { saved: false, error: String(e) }; }
}
try {
  await eda.dmt_EditorControl.zoomToAllPrimitives(tabId);
  await new Promise(r => setTimeout(r, 800));
  const blob = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId);
  if (blob) {
    const path = outDir + "/pcb.png";
    const ok = await eda.sys_FileSystem.saveFileToFileSystem(path, blob);
    res.pcb_png = { saved: !!ok, path, size: blob.size || 0, type: blob.type || "" };
  } else { res.pcb_png = { saved: false, error: "画布截图为空" }; }
} catch (e) { res.pcb_png = { saved: false, error: String(e) }; }
// 原理图 PNG（多页时接口可能返回 zip）
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
let firstPage = null;
for (const s of schs) { if (s && s.page && s.page.length) { firstPage = s.page[0]; break; } }
if (firstPage) {
  try {
    const stab = await eda.dmt_EditorControl.openDocument(firstPage.uuid);
    const sready = stab ? await eda.dmt_EditorControl.waitForDocumentReady(stab, 30000) : false;
    const sc = sready ? await eda.sch_Document.waitForAllDocsConsistent() : null;
    if (sready && sc && sc.ok && !sc.timeout) {
      // 打开原理图页后稍等画布/渲染稳定再导 PNG（不保证解决重开工程后模板未渲染，见 schematic-playbook 已知差异）
      await new Promise(r => setTimeout(r, 800));
      const png = await eda.sch_ManufactureData.getPngFile("schematic", { width: 1600 });
      if (png) {
        const isZip = /\.zip$/i.test(png.name || "") || /zip/i.test(png.type || "");
        const fileName = isZip ? "schematic.zip" : "schematic.png";
        await save("schematic_png", png, fileName);
      } else { res.schematic_png = { saved: false, error: "接口返回空" }; }
    } else { res.schematic_png = { saved: false, error: "原理图页未就绪或画布未一致" }; }
  } catch (e) { res.schematic_png = { saved: false, error: String(e) }; }
}
return { ok: true, pcb: { name: target.name, uuid: target.uuid }, files: res };
"""

_JS_MEASURE_PCB = r"""
const safe = async (fn, fallback) => { try { const v = await fn(); return (v === undefined || v === null) ? fallback : v; } catch (e) { return fallback; } };
const countRatlines = async () => {
  let total = 0, nets = new Set(), count = 0, cursor = undefined;
  for (let i = 0; i < 100; i++) {
    const r = await eda.pcb_Document.getRatlines({ limit: 200, cursor });
    const items = (r && r.items) || [];
    count += items.length;
    items.forEach(it => { if (it && it.net) nets.add(it.net); });
    if (r && typeof r.total === "number") total = r.total;
    if (!r || !r.hasMore || !r.nextCursor) break;
    cursor = r.nextCursor;
  }
  if (total === 0 && count > 0) total = count;
  return { total: total, connections: count, nets: Array.from(nets) };
};
const measureNow = async () => {
  const rat = await countRatlines();
  const netsRaw = await safe(() => eda.pcb_Net.getAllNets(), null);
  const nets = Array.isArray(netsRaw) ? netsRaw.map(n => ({ net: n.net, length: Math.round((Number(n.length) || 0) * 100) / 100 })) : null;
  const viasRaw = await safe(() => eda.pcb_PrimitiveVia.getAll(), null);
  const vias = Array.isArray(viasRaw) ? viasRaw.length : null;
  let tracks = null;
  const lines = await safe(() => eda.pcb_PrimitiveLine.getAll(), null);
  if (Array.isArray(lines)) {
    const widths = lines.map(x => { try { return x.getState_LineWidth(); } catch (e) { return null; } }).filter(w => typeof w === "number");
    tracks = { count: lines.length, min_width_mil: widths.length ? Math.min(...widths) : null, max_width_mil: widths.length ? Math.max(...widths) : null };
  }
  return { ratlines: rat, nets: nets, vias: vias, tracks: tracks };
};
const out = { ok: false };
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const pcbName = __PCB_NAME__;
const pcb = pcbName ? pcbs.find(p => p.name === pcbName) : pcbs[0];
if (!pcb) return { ok: false, error: "工程里没有可布线的 PCB" };
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
if (!tabId) return { ok: false, error: "openDocument 失败" };
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000);
if (!ready) return { ok: false, error: "PCB 未就绪" };
await new Promise(r => setTimeout(r, 800));
const before = await measureNow();
const allLayers = await safe(() => eda.pcb_Layer.getAllLayers(), []);
const signalLayers = (Array.isArray(allLayers) ? allLayers : [])
  .filter(l => l && l.type === "SIGNAL" && l.layerStatus === 1)
  .sort((a, b) => a.id - b.id);
if (!signalLayers.length) return { ok: false, error: "未找到启用的信号层", before };
const layerCfg = signalLayers.map((l, i) => ({ id: l.id, dir: (i % 2 === 0) ? "V" : "H" }));
const widths = __WIDTHS__;
const classes = [
  { name: "PWR_5V", nets: ["VBUS*", "5V*", "+5V", "*_5V", "VIN", "BAT*"], width: widths.power_5v, priority: 30 },
  { name: "PWR_3V3", nets: ["*3V3*", "*3.3V*", "VCC*", "VDD*"], width: widths.power_3v3, priority: 20 },
  { name: "GND", nets: ["GND", "AGND", "DGND", "PGND"], width: widths.gnd, priority: 15 },
  { name: "SIG", nets: ["*"], width: widths.signal, priority: 1 }
];
let pairClasses = [];
try {
  const dp = await eda.pcb_Drc.getAllDifferentialPairs();
  const list = Array.isArray(dp) ? dp : Object.values(dp || {});
  pairClasses = list.filter(Boolean).map(p => ({
    name: p.name || "",
    pairs: [p.name || p.positiveNet].filter(Boolean),
    layers: signalLayers.map(l => l.id)
  }));
} catch (e) {}
const mode = __MODE__;
const props = {
  optimization: EPCB_AutoRoutingOptimization.ULTRA_FAST,
  existingPrimitiveMode: mode === "remove" ? EPCB_AutoRoutingExistingPrimitiveMode.REMOVE : EPCB_AutoRoutingExistingPrimitiveMode.KEEP,
  engineConfig: { layers: layerCfg, classes: classes, pairClasses: pairClasses }
};
const t0 = Date.now();
let handle = null;
try { handle = await eda.pcb_Document.startAutoRouting(props); } catch (e) {
  return { ok: false, stage: "start", error: String(e), before: before, props_summary: { layers: layerCfg, classes: classes, mode: mode } };
}
if (!handle || !handle.jobId) return { ok: false, stage: "start", error: "startAutoRouting 未返回 jobId", before: before };
const jobId = handle.jobId;
const timeline = [];
let status = null;
let lastProgress = -1;
let lastProgressAt = Date.now();
while (Date.now() - t0 < __TIMEOUT_MS__) {
  try { status = await eda.pcb_Document.getAutoJobStatus(jobId); } catch (e) {
    status = { jobId: jobId, state: "failed", progress: 0, error: { code: "STATUS_ERROR", message: String(e) } };
    break;
  }
  if (!status) {
    status = { jobId: jobId, state: "failed", progress: 0, error: { code: "JOB_NOT_FOUND", message: "getAutoJobStatus 返回空" } };
    break;
  }
  const last = timeline[timeline.length - 1];
  if (!last || last.state !== status.state || last.progress !== status.progress) {
    timeline.push({ t: Date.now() - t0, state: status.state, progress: status.progress, partial: status.partial });
  }
  if (status.progress !== lastProgress) { lastProgress = status.progress; lastProgressAt = Date.now(); }
  if (["completed", "failed", "canceled"].includes(status.state)) break;
  if (Date.now() - lastProgressAt > __STALL_MS__) {
    try { await eda.pcb_Document.cancelAutoJob(jobId); } catch (e) {}
    status = Object.assign({}, status, { state: "canceled", error: { code: "STALL_TIMEOUT", message: "进度停滞超时，已取消" } });
    break;
  }
  await new Promise(r => setTimeout(r, __POLL_MS__));
}
let timedOut = false;
if (status && !["completed", "failed", "canceled"].includes(status.state)) {
  timedOut = true;
  try { await eda.pcb_Document.cancelAutoJob(jobId); } catch (e) {}
  status = Object.assign({}, status, { state: "canceled", error: { code: "TIMEOUT", message: "作业超时，已取消" } });
}
const elapsedMs = Date.now() - t0;
let logSummary = null;
try {
  const lg = await eda.pcb_Document.getAutoJobLog(jobId);
  const logs = (lg && lg.logs) || [];
  logSummary = { progress: lg && lg.progress, logCount: logs.length, tail: logs.slice(-10) };
} catch (e) { logSummary = { error: String(e) }; }
await new Promise(r => setTimeout(r, 1200));
const after = await measureNow();
let drc = null;
try {
  const d = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
  drc = { mode: "detailed", state: d.state, totalCount: d.totalCount, failedItems: d.failedItems, groups: (d.groups || []).filter(g => g.count > 0), sample: (d.violations || []).slice(0, 5) };
} catch (e) {
  const errText = String(e);
  let last = null;
  try { last = await eda.pcb_Drc.getDrcResult(); } catch (e2) {}
  if (last) {
    drc = { mode: "detailed_error", error: errText, state: last.state, totalCount: last.totalCount, failedItems: last.failedItems, groups: (last.groups || []).filter(g => g.count > 0), sample: (last.violations || []).slice(0, 5) };
  } else {
    drc = { mode: "error", error: errText, state: "incomplete", totalCount: 0, failedItems: 1, groups: [], sample: [] };
  }
}
let shot = null;
try {
  await eda.dmt_EditorControl.zoomToAllPrimitives(tabId);
  await new Promise(r => setTimeout(r, 800));
  const blob = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId);
  if (blob) {
    const path = __SHOT_PATH__;
    const saved = await eda.sys_FileSystem.saveFileToFileSystem(path, blob);
    shot = { saved: !!saved, path: path, size: blob.size || 0, type: blob.type || "" };
  } else { shot = { saved: false, error: "画布截图为空" }; }
} catch (e) { shot = { saved: false, error: String(e) }; }
return {
  ok: true,
  pcb: { name: pcb.name, uuid: pcb.uuid },
  job: {
    jobId: jobId, state: status ? status.state : null, progress: status ? status.progress : null,
    error: (status && status.error) || null, partial: status ? status.partial : null,
    elapsed_ms: elapsedMs, timed_out: timedOut, timeline: timeline
  },
  log: logSummary,
  props_summary: { layers: layerCfg, classes: classes, pair_class_count: pairClasses.length, mode: mode },
  before: before,
  after: after,
  drc: drc,
  screenshot: shot
};
"""


_JS_MEASURE_CURRENT = r"""
const safe = async (fn, fallback) => { try { const v = await fn(); return (v === undefined || v === null) ? fallback : v; } catch (e) { return fallback; } };
const countRatlines = async () => {
  let total = 0, count = 0, nets = new Set(), cursor = undefined;
  for (let i = 0; i < 100; i++) {
    const r = await eda.pcb_Document.getRatlines({ limit: 200, cursor });
    const items = (r && r.items) || [];
    count += items.length;
    items.forEach(it => { if (it && it.net) nets.add(it.net); });
    if (r && typeof r.total === "number") total = r.total;
    if (!r || !r.hasMore || !r.nextCursor) break;
    cursor = r.nextCursor;
  }
  if (total === 0 && count > 0) total = count;
  return { total: total, connections: count, nets: Array.from(nets) };
};
const measureNow = async () => {
  const rat = await countRatlines();
  const netsRaw = await safe(() => eda.pcb_Net.getAllNets(), null);
  const nets = Array.isArray(netsRaw) ? netsRaw.map(n => ({ net: n.net, length: Math.round((Number(n.length) || 0) * 100) / 100 })) : null;
  const viasRaw = await safe(() => eda.pcb_PrimitiveVia.getAll(), null);
  const vias = Array.isArray(viasRaw) ? viasRaw.length : null;
  let tracks = null;
  const lines = await safe(() => eda.pcb_PrimitiveLine.getAll(), null);
  if (Array.isArray(lines)) {
    const widths = lines.map(x => { try { return x.getState_LineWidth(); } catch (e) { return null; } }).filter(w => typeof w === "number");
    tracks = { count: lines.length, min_width_mil: widths.length ? Math.min(...widths) : null, max_width_mil: widths.length ? Math.max(...widths) : null };
  }
  return { ratlines: rat, nets: nets, vias: vias, tracks: tracks };
};
const pcbsRaw = await safe(() => eda.dmt_Pcb.getAllPcbsInfo(), []);
const pcbs = Array.isArray(pcbsRaw) ? pcbsRaw : [];
const pcbName = __PCB_NAME__;
const pcb = pcbName ? pcbs.find(p => p.name === pcbName) : pcbs[0];
if (!pcb) return { ok: false, error: "工程里没有可量测的 PCB" };
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
if (!tabId) return { ok: false, error: "openDocument 失败" };
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000);
if (!ready) return { ok: false, error: "PCB 未就绪" };
await new Promise(r => setTimeout(r, 800));
const measure = await measureNow();
let drc;
try {
  const d = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
  drc = { mode: "detailed", state: d.state, totalCount: d.totalCount, failedItems: d.failedItems, groups: (d.groups || []).filter(g => g.count > 0), sample: (d.violations || []).slice(0, 5) };
} catch (e) {
  const errText = String(e);
  let last = null;
  try { last = await eda.pcb_Drc.getDrcResult(); } catch (e2) {}
  if (last) {
    drc = { mode: "detailed_error", error: errText, state: last.state, totalCount: last.totalCount, failedItems: last.failedItems, groups: (last.groups || []).filter(g => g.count > 0), sample: (last.violations || []).slice(0, 5) };
  } else {
    drc = { mode: "error", error: errText, state: "incomplete", totalCount: 0, failedItems: 1, groups: [], sample: [] };
  }
}
return { ok: true, pcb: { name: pcb.name, uuid: pcb.uuid }, measure: measure, drc: drc };
"""


_JS_BUILD_SCHEMATIC = r"""
const IR = __IR_JSON__;
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const must = (r, what) => { if (!r || !r.ok) throw new Error(what + ': ' + JSON.stringify(r)); return r.value; };
try {
  const sysLibUuid = await eda.lib_LibrariesList.getSystemLibraryUuid();
  const info = await eda.dmt_Project.getCurrentProjectInfo();
  const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
  const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  if (!sysLibUuid) throw new Error('无法读取系统库 UUID');
  if (!info || !info.uuid) throw new Error('无法读取当前工程信息');
  if (!schematics || !schematics.length || !pages || !pages.length) throw new Error('文档树未就绪：缺少原理图或图页');
  const identity = { projectId: info.uuid, schematicName: schematics[0].name, pageName: pages[0].name };

  // 只允许空白图页：避免在已有设计上叠加出重复器件/导线。
  const tabId = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
  if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000))) throw new Error('原理图页未就绪');
  await sleep(400);
  try { await eda.sch_Document.waitForAllDocsConsistent(); } catch (e) {}
  const existing = await eda.sch_PrimitiveComponent.getAll();
  if (Array.isArray(existing) && existing.some(c => {
    try { return c.getState_ComponentType() === 'part'; } catch (e) { return false; }
  })) {
    throw new Error('原理图页不是空的：v0 最小电路写入器只支持空骨架工程');
  }

  // 图纸模板（A4 图框 + 标题栏）：系统库里是 DRAWING 类型特殊符号，按普通器件放置后隐藏自动分配的位号。
  const sheetCfg = IR.schematic.sheet || null;
  let sheet = null;
  let titleBlock = null;
  if (sheetCfg && sheetCfg.drawing_symbol) {
    const rawList = await eda.lib_Device.search(sheetCfg.drawing_symbol, sysLibUuid, undefined, ELIB_SymbolType.DRAWING, 10, 1);
    const list = Array.isArray(rawList) ? rawList : ((rawList && rawList.items) || []);
    const exact = list.find(x => x && x.name === sheetCfg.drawing_symbol);
    if (!exact) throw new Error('系统库找不到图纸模板：' + sheetCfg.drawing_symbol);
    const placedSheet = must(await eda.sch_SourcePrimitiveComponent.add({
      ...identity, libraryUuid: sysLibUuid, name: exact.name, x: 0, y: 0, rotation: 0,
    }), '放置图纸模板 ' + sheetCfg.drawing_symbol);
    // 图纸模板放置后 EDA 会占用默认位号 U1，导致真实器件 U1（如 LDO）重名；改成专用隐藏位号。
    const renamedSheet = await eda.sch_SourcePrimitiveComponent.update({
      ...identity, primitiveId: placedSheet.primitiveId, designator: 'SHEET',
    });
    if (!renamedSheet || !renamedSheet.ok) {
      throw new Error('图纸模板位号改为 SHEET 失败: ' + JSON.stringify(renamedSheet));
    }
    try {
      await eda.sch_SourcePrimitiveComponent.updateAttribute({
        ...identity, primitiveId: placedSheet.primitiveId, key: 'Designator', keyVisible: false, valueVisible: false,
      });
    } catch (e) {}
    sheet = { primitiveId: placedSheet.primitiveId, name: exact.name, designator: 'SHEET' };
    if (sheetCfg.show_title_block || sheetCfg.title_block) {
      let ready = false;
      for (let i = 0; i < 30; i++) {
        try {
          const pi = await eda.dmt_Schematic.getSchematicPageInfo(pages[0].uuid);
          if (pi && pi.titleBlockData && Object.keys(pi.titleBlockData).length > 0) { ready = true; break; }
        } catch (e) {}
        await sleep(300);
      }
      if (!ready) throw new Error('图页明细表未就绪，无法写入标题栏');
      const tbPatch = {};
      for (const [key, item] of Object.entries(sheetCfg.title_block || {})) {
        tbPatch[key] = { showTitle: !!item.showTitle, showValue: !!item.showValue, value: item.value };
      }
      const modified = await eda.dmt_Schematic.modifySchematicPageTitleBlock(sheetCfg.show_title_block !== false, tbPatch);
      titleBlock = { modified: !!modified, patch: Object.keys(tbPatch) };
    }
  }
  if (sheetCfg && !sheet) throw new Error('schematic.sheet 缺少 drawing_symbol');

  const resolveDevice = async (c) => {
    let lastErr = null;
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const list = await eda.lib_Device.searchByProperties({ supplierId: c.supplier_part }, undefined, undefined, undefined, 5, 1);
        const items = Array.isArray(list) ? list : [];
        const exact = items.find(x => x && x.name === c.library_name);
        if (!exact) {
          const names = items.map(x => x && x.name).filter(Boolean).join(', ') || '无结果';
          throw new Error('系统库找不到 ' + c.supplier_part + ' / ' + c.library_name + '（候选：' + names + '）');
        }
        return exact;
      } catch (e) {
        lastErr = e;
        if (!String(e).includes('DOCUMENT_NOT_READY')) break;
        await sleep(500);
      }
    }
    throw lastErr;
  };

  const components = [];
  for (const c of IR.components) {
    const item = await resolveDevice(c);
    const opts = {
      ...identity,
      libraryUuid: sysLibUuid,
      name: item.name,
      x: c.schematic.x,
      y: c.schematic.y,
      designator: c.designator,
      rotation: c.schematic.rotation || 0,
    };
    if (c.properties && Object.keys(c.properties).length) opts.properties = c.properties;
    const added = must(await eda.sch_SourcePrimitiveComponent.add(opts), '放置器件 ' + c.designator);
    const got = must(await eda.sch_SourcePrimitiveComponent.get({ ...identity, primitiveId: added.primitiveId }), '回读器件 ' + c.designator);
    if (got.designator !== c.designator) throw new Error('位号不一致：期望 ' + c.designator + '，实际 ' + got.designator);
    const pins = {};
    for (const p of (got.pins || [])) pins[String(p.pinNumber)] = { x: p.x, y: p.y, pinName: p.pinName, pinId: p.pinId };
    if (c.attr_positions && typeof c.attr_positions === 'object') {
      for (const [key, pos] of Object.entries(c.attr_positions)) {
        const ar = await eda.sch_SourcePrimitiveComponent.updateAttribute({
          ...identity, primitiveId: got.primitiveId, key, x: pos.x, y: pos.y,
        });
        if (!ar || !ar.ok) throw new Error('调整属性位置失败 ' + c.designator + '.' + key + ': ' + JSON.stringify(ar));
      }
    }
    components.push({
      key: c.key || c.designator,
      designator: got.designator,
      primitiveId: got.primitiveId,
      supplierPart: c.supplier_part,
      resolvedName: item.name,
      footprintName: item.footprint ? item.footprint.name : null,
      pins,
    });
  }

  // 实测：Source Wire.add 每次调用是独立导线组；单段连续折线直接接「引脚 ↔ 电源符号锚点 / 另一引脚」时
  // 可不写 net（图上不重复显示网络名，网络名由电源符号或引脚决定）；需要显式命名/跨组并网时才写 net。
  const wires = [];
  for (const w of IR.schematic.wires) {
    const line = [];
    for (const pt of w.points) line.push(pt[0], pt[1]);
    const opts = { ...identity, line };
    if (w.net) opts.net = w.net;
    const res = must(await eda.sch_SourcePrimitiveWire.add(opts), '写导线 ' + (w.net || '（电源符号连接）'));
    wires.push({ net: res.net || null, declaredNet: w.net || null, primitiveId: res.primitiveId, points: w.points });
  }

  const texts = [];
  for (const t of (IR.schematic.texts || [])) {
    const r = await eda.sch_SourcePrimitiveText.add({ ...identity, text: t.text, x: t.x, y: t.y, rotation: t.rotation || 0 });
    if (!r || !r.ok) throw new Error('写图面注释失败 ' + t.text + ': ' + JSON.stringify(r));
    texts.push({ text: t.text, x: t.x, y: t.y, primitiveId: (r.value && r.value.primitiveId) || null });
  }

  const flagTypes = {
    power: ESCH_SourcePrimitiveComponentNetFlagType.POWER,
    ground: ESCH_SourcePrimitiveComponentNetFlagType.GROUND,
  };
  const flags = [];
  for (const f of (IR.schematic.power_flags || [])) {
    const type = flagTypes[f.kind];
    if (!type) throw new Error('未知电源符号类型：' + f.kind);
    const res = must(await eda.sch_SourcePrimitiveComponent.addNetFlag({
      ...identity, type, net: f.net, x: f.x, y: f.y, rotation: f.rotation || 0,
    }), '放置网络符号 ' + f.net);
    flags.push({ kind: f.kind, net: f.net, x: f.x, y: f.y, primitiveId: res.primitiveId });
  }

  // 未用引脚显式 NC（参考官方开发板：未用引脚全部标 X，避免悬空/误判漏接）
  const noConnects = [];
  for (const ref of (IR.schematic.no_connects || [])) {
    const rawRef = String(ref);
    const cut = rawRef.indexOf('-');
    if (cut < 1) throw new Error('no_connects 写法非法：' + rawRef);
    const des = rawRef.slice(0, cut), pinNum = rawRef.slice(cut + 1);
    const comp = components.find(c => c.designator === des);
    if (!comp) throw new Error('no_connects 引用了不存在的器件：' + rawRef);
    const pin = comp.pins[pinNum];
    if (!pin || !pin.pinId) {
      throw new Error('no_connects 找不到引脚：' + rawRef + '（可用引脚：' + Object.keys(comp.pins).join(',') + '）');
    }
    const nr = await eda.sch_SourcePin.setNoConnect({
      ...identity, primitiveId: comp.primitiveId, pinId: pin.pinId, noConnect: true,
    });
    if (!nr || !nr.ok) throw new Error('设置 No-Connect 失败 ' + rawRef + ': ' + JSON.stringify(nr));
    noConnects.push({
      ref: rawRef, designator: des, pinNumber: pinNum, primitiveId: comp.primitiveId, pinId: pin.pinId,
      noConnect: !(nr.value && nr.value.noConnect === false),
    });
  }

  // 功能块外框 + 标题：外框用 Source 矩形（稳定写盘）；标题优先用旧图元接口写紫色粗体，失败回退 Source 文本
  const blocks = [];
  for (const b of (IR.schematic.blocks || [])) {
    const rect = must(await eda.sch_SourcePrimitiveRectangle.add({
      ...identity, x: b.x, y: b.y, width: b.width, height: b.height,
    }), '写功能块图框 ' + (b.title || ''));
    blocks.push({
      x: b.x, y: b.y, width: b.width, height: b.height, title: b.title || null,
      title_x: (b.title_x !== undefined) ? b.title_x : b.x + 12,
      title_y: (b.title_y !== undefined) ? b.title_y : b.y + b.height - 16,
      title_size: b.title_size || 22,
      primitiveId: (rect && rect.primitiveId) || null,
    });
  }
  const blockTitles = [];
  if (blocks.some(b => b.title)) {
    try { await eda.sch_Document.waitForAllDocsConsistent(); } catch (e) {}
    for (const b of blocks) {
      if (!b.title) continue;
      let styled = false;
      try {
        const t = await eda.sch_PrimitiveText.create(
          b.title_x, b.title_y, b.title, 0, '#9900FF', 'Arial', b.title_size, true, false, false, 1
        );
        if (t) {
          blockTitles.push({
            text: b.title, x: b.title_x, y: b.title_y,
            primitiveId: t.getState_PrimitiveId ? t.getState_PrimitiveId() : null, style: 'legacy',
          });
          styled = true;
        }
      } catch (e) {}
      if (!styled) {
        const tr = await eda.sch_SourcePrimitiveText.add({
          ...identity, text: b.title, x: b.title_x, y: b.title_y, rotation: 0,
        });
        if (!tr || !tr.ok) throw new Error('写功能块标题失败 ' + b.title + ': ' + JSON.stringify(tr));
        blockTitles.push({
          text: b.title, x: b.title_x, y: b.title_y,
          primitiveId: (tr.value && tr.value.primitiveId) || null, style: 'source',
        });
      }
    }
  }

  let persist = null;
  try { persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: info.uuid, timeoutMs: 15000 }); }
  catch (e) { persist = { error: String(e) }; }
  await sleep(1200);
  return {
    ok: true,
    projectId: info.uuid,
    pageUuid: pages[0].uuid,
    schematicUuid: schematics[0].uuid,
    identity,
    sheet,
    titleBlock,
    texts,
    blocks,
    blockTitles,
    noConnects,
    components,
    wires,
    flags,
    persist,
  };
} catch (e) {
  return { ok: false, error: String(e) };
}
"""

_JS_BUILD_PCB = r"""
const IR = __IR_JSON__;
const pcbName = __PCB_NAME__;
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
try {
  const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  const target = pcbName ? (pcbs || []).find(p => p.name === pcbName) : (pcbs || [])[0];
  if (!target) throw new Error('工程里没有目标 PCB' + (pcbName ? '：' + pcbName : ''));
  const tabId = await eda.dmt_EditorControl.openDocument(target.uuid);
  if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000))) throw new Error('PCB 未就绪');
  await eda.dmt_EditorControl.activateDocument(tabId);
  await sleep(500);

  const preIds = await eda.pcb_PrimitiveComponent.getAllPrimitiveId();
  if (Array.isArray(preIds) && preIds.length > 0) {
    throw new Error('PCB 里已有器件：v0 最小布局器只支持空骨架导入');
  }
  const imported = await eda.pcb_Document.importChanges(undefined, true);
  if (!imported) throw new Error('PCB importChanges(force=true) 返回 false');
  await sleep(900);

  const ids = await eda.pcb_PrimitiveComponent.getAllPrimitiveId();
  const raw = ids && ids.length ? await eda.pcb_PrimitiveComponent.get(ids) : [];
  const comps = Array.isArray(raw) ? raw : (raw ? [raw] : []);
  const byDes = {};
  for (const c of comps) byDes[c.getState_Designator()] = c;
  const expected = IR.components.map(c => c.designator);
  const missing = expected.filter(d => !byDes[d]);
  if (missing.length) throw new Error('PCB 导入后缺少器件：' + missing.join(', '));
  const extra = Object.keys(byDes).filter(d => !expected.includes(d));
  if (extra.length) throw new Error('PCB 导入后出现未声明器件：' + extra.join(', '));

  const o = IR.board.outline_mil;
  let poly;
  let polyPoints = null;
  let outlinePath = null;
  if (Array.isArray(o.points) && o.points.length >= 3) {
    polyPoints = o.points.slice();
    if (polyPoints.length > 3 && polyPoints[0][0] === polyPoints[polyPoints.length - 1][0] && polyPoints[0][1] === polyPoints[polyPoints.length - 1][1]) {
      polyPoints = polyPoints.slice(0, -1);
    }
    const path = [];
    for (let i = 0; i < polyPoints.length; i++) {
      path.push(polyPoints[i][0], polyPoints[i][1]);
      if (i === 0) path.push('L');
    }
    path.push(polyPoints[0][0], polyPoints[0][1]);
    outlinePath = path;
    poly = eda.pcb_MathPolygon.createPolygon(path);
  } else {
    const radius = typeof o.radius === 'number' ? o.radius : 0;
    poly = eda.pcb_MathPolygon.createPolygon(['R', o.x, o.y, o.width, o.height, 0, radius]);
  }
  if (!poly) throw new Error('板框多边形创建失败');
  const outline = await eda.pcb_PrimitivePolyline.create('', 11, poly, o.line_width || 10, false);
  if (!outline) throw new Error('板框创建失败（BOARD_OUTLINE 层 11）');
  const outlineLayer = outline.getState_Layer();
  const outlineInfo = polyPoints
    ? { shape: 'polygon', points: polyPoints, line_width: o.line_width || 10 }
    : { shape: (o.radius || 0) > 0 ? 'rounded_rect' : 'rect', x: o.x, y: o.y, width: o.width, height: o.height, radius: o.radius || 0 };

  const padNum = (p) => {
    try {
      const v = p.getState_PadNumber;
      if (typeof v === 'function') return v.call(p);
      if (v !== undefined && v !== null) return v;
      const n = p.getState_Number;
      if (typeof n === 'function') return n.call(p);
      if (n !== undefined && n !== null) return n;
    } catch (e) {}
    return null;
  };

  const placed = [];
  for (const c of IR.components) {
    const comp = byDes[c.designator];
    const p = c.placement;
    if (!p) throw new Error('缺少布局坐标：' + c.designator);
    await eda.pcb_PrimitiveComponent.modify(comp.getState_PrimitiveId(), { x: p.x, y: p.y, rotation: p.rotation || 0 });
    const got = await eda.pcb_PrimitiveComponent.get(comp.getState_PrimitiveId());
    if (!got) throw new Error('布局后回读失败：' + c.designator);
    const pads = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(got.getState_PrimitiveId());
    const padList = (Array.isArray(pads) ? pads : []).map(pd => ({
      number: padNum(pd), net: pd.getState_Net(), x: pd.getState_X(), y: pd.getState_Y(),
    }));
    placed.push({
      designator: c.designator,
      primitiveId: got.getState_PrimitiveId(),
      x: got.getState_X(), y: got.getState_Y(), rotation: got.getState_Rotation(),
      pads: padList,
    });
  }
  await sleep(600);

  // 可选板级收尾：非金属化安装孔 + GND/电源覆铜（与设计规则/DRC 联动，创建后统一重建铜区）
  const boardCfg = IR.board || {};
  const makePoly = (inset) => {
    const d = typeof inset === 'number' ? inset : 0;
    if (Array.isArray(o.points) && o.points.length >= 3) {
      if (d > 0) throw new Error('多边形板框暂不支持 copper_pours.inset>0（请写 0 或改用圆角矩形）');
      return eda.pcb_MathPolygon.createPolygon(outlinePath);
    }
    const r = Math.max(0, (typeof o.radius === 'number' ? o.radius : 0) - d);
    return eda.pcb_MathPolygon.createPolygon(['R', o.x + d, o.y - d, o.width - 2 * d, o.height - 2 * d, 0, r]);
  };
  const holesOut = [];
  for (const [i, h] of ((boardCfg.mounting_holes) || []).entries()) {
    const pad = await eda.pcb_PrimitivePad.create(
      12, ' ', h.x, h.y, 0,
      ['ELLIPSE', h.diameter, h.diameter], '', ['ROUND', h.diameter],
      0, 0, 0, !!h.plated, 0
    );
    holesOut.push({
      id: pad && pad.getState_PrimitiveId ? pad.getState_PrimitiveId() : null,
      x: h.x, y: h.y, diameter: h.diameter, plated: !!h.plated,
    });
  }
  const poursOut = [];
  for (const [i, p] of ((boardCfg.copper_pours) || []).entries()) {
    const pPoly = makePoly(p.inset || 0);
    const pour = await eda.pcb_PrimitivePour.create(
      p.net, p.layer, pPoly, p.fill || 'solid', !!p.preserve_silos,
      p.name || (p.net + '_' + p.layer), p.priority ?? 0, p.line_width || 10, false
    );
    poursOut.push({
      id: pour && pour.getState_PrimitiveId ? pour.getState_PrimitiveId() : null,
      net: pour && pour.getState_Net ? pour.getState_Net() : p.net,
      layer: pour && pour.getState_Layer ? pour.getState_Layer() : p.layer,
      name: pour && pour.getState_PourName ? pour.getState_PourName() : (p.name || ''),
      priority: pour && pour.getState_PourPriority ? pour.getState_PourPriority() : (p.priority ?? 0),
    });
  }
  let pouredCount = 0;
  if (poursOut.length) {
    await sleep(250);
    const poured = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
    pouredCount = Array.isArray(poured) ? poured.length : 0;
    await sleep(600);
  }

  return {
    ok: true,
    pcb: { name: target.name, uuid: target.uuid, tabId },
    imported: true,
    outline: { primitiveId: outline.getState_PrimitiveId(), layer: outlineLayer, ...outlineInfo },
    placed,
    mounting_holes: holesOut,
    pours: poursOut,
    poured_count: pouredCount,
  };
} catch (e) {
  return { ok: false, error: String(e) };
}
"""


def _inject(script: str, **values: Any) -> str:
    out = script
    for key, val in values.items():
        token = f"__{key}__"
        if isinstance(val, str):
            rep = json.dumps(val, ensure_ascii=False)
        elif isinstance(val, bool):
            rep = "true" if val else "false"
        elif isinstance(val, (int, float)):
            rep = str(val)
        else:
            rep = json.dumps(val, ensure_ascii=False)
        if token not in out:
            raise DriverError(f"内部模板缺少占位符 {token}")
        out = out.replace(token, rep)
    return out


# --------------------------------------------------------------------------- 驱动主体
class LcedaDriver:
    """托管模式下的 lceda-pro 操作驱动；只操作调用方传入的 session。"""

    def __init__(self, client: LcedaClient | None = None, poll_interval_s: float = 0.8):
        self.client = client or LcedaClient()
        self.poll_interval_s = max(0.2, float(poll_interval_s))

    # ------------------------------------------------------------------ 底层调用
    def _invoke(self, session: str, script: str, timeout_ms: int = 120000) -> dict:
        env: Envelope = self.client.invoke(session, code=script, timeout_ms=timeout_ms)
        env.require_ok()
        val = env.value
        if not isinstance(val, dict):
            raise DriverError(f"EDA 返回空值或非对象（业务结果未产生）：{val!r}")
        if val.get("ok") is False:
            raise DriverError(f"EDA 业务失败：{val.get('error') or json.dumps(val, ensure_ascii=False)[:300]}")
        return val

    def _open(self, path: Path, headless: bool = True) -> str:
        env = self.client.open(path, headless=headless)
        env.require_ok()
        val = env.value if isinstance(env.value, dict) else {}
        sid = val.get("sessionId")
        if not sid:
            raise DriverError(f"open 未返回 sessionId：{env.value!r}")
        return str(sid)

    # ------------------------------------------------------------------ 会话 / 工程
    def close_session(self, session: str) -> bool:
        try:
            env = self.client.session_close(session, destroy=True)
            env.require_ok()
            return True
        except LcedaError:
            return False

    def project_tree(self, session: str, settle_ms: int = 0, wait_ms: int = 15000) -> dict:
        script = _inject(_JS_PROJECT_TREE, SETTLE_MS=int(settle_ms), WAIT_MS=int(wait_ms))
        raw = self._invoke(session, script, timeout_ms=max(60000, settle_ms + wait_ms + 20000))
        return {
            "ok": True,
            "ready": bool(raw.get("ready")),
            "info": raw.get("info"),
            "boards": raw.get("boards") or [],
            "schematics": raw.get("schematics") or [],
            "pcbs": raw.get("pcbs") or [],
            "pages": raw.get("pages") or [],
        }

    def wait_project_ready(self, session: str, settle_ms: int = 2500, wait_ms: int = 15000) -> dict:
        last: dict = {}
        for attempt in range(3):
            tree = self.project_tree(session, settle_ms=settle_ms if attempt == 0 else 400, wait_ms=wait_ms)
            last = tree
            if tree.get("ready") and tree.get("info") and tree.get("boards"):
                return tree
            time.sleep(0.6)
        raise DriverError(f"工程未就绪（ready={last.get('ready')}，info={last.get('info')}）")

    def open_project(self, project: str | Path, headless: bool = True) -> dict:
        path = Path(project).expanduser().resolve()
        if not path.is_file():
            raise DriverError(f"找不到工程文件：{path}")
        sid = self._open(path, headless=headless)
        tree = self.wait_project_ready(sid)
        return {"session_id": sid, "project_path": str(path), "tree": tree}

    def create_board(self, session: str) -> dict:
        return self._invoke(session, _JS_CREATE_BOARD, timeout_ms=45000)

    def init_project(self, workspace: str | Path, name: str | None = None, description: str = "",
                     headless: bool = True) -> dict:
        """在运行工作区生成/复用骨架工程并打开 headless 会话；首开骨架自动补一次重开刷新工程树。"""
        path = scaffold_project(workspace, name=name, description=description)
        sid = self._open(path, headless=headless)
        try:
            tree = self.wait_project_ready(sid)
            has_pcb = any(b.get("pcb") for b in tree.get("boards") or [])
            has_pages = any((b.get("schematic") or {}).get("pages") for b in tree.get("boards") or [])
            if not (has_pcb and has_pages):
                # 新建骨架首次打开时文档树可能滞后；关闭后重开一次即可读到完整树（实测）
                self.close_session(sid)
                sid = self._open(path, headless=headless)
                tree = self.wait_project_ready(sid)
                has_pcb = any(b.get("pcb") for b in tree.get("boards") or [])
                has_pages = any((b.get("schematic") or {}).get("pages") for b in tree.get("boards") or [])
            if not (has_pcb and has_pages):
                self.create_board(sid)
                tree = self.wait_project_ready(sid, settle_ms=500, wait_ms=10000)
            return {"session_id": sid, "project_path": str(path), "tree": tree}
        except Exception:
            self.close_session(sid)
            raise

    # ------------------------------------------------------------------ 结构化写入（最小电路闭环）
    def build_minimal(self, session: str, ir: dict | None = None, pcb_name: str | None = None) -> dict:
        """按结构化 IR 在空骨架上写入原理图、导入 PCB、建板框并放置器件。

        写后自动对账：ERC errors 必须为 0，原理图网表、PCB 焊盘网络、PCB 网表必须与 IR 的
        `nets` 逐项一致；任何不一致都抛 DriverError，不靠模型“看起来连上了”。
        """
        ir = require_valid(ir if ir is not None else minimal_blinky_ir())
        expected = {str(k): {str(p) for p in v} for k, v in ir["nets"].items()}

        sch_raw = self._invoke(
            session,
            _inject(_JS_BUILD_SCHEMATIC, IR_JSON=ir),
            timeout_ms=120000,
        )
        page_uuid = sch_raw.get("pageUuid")
        if not page_uuid:
            raise DriverError("原理图写入未返回图页 UUID")
        # 语义强校验：每个库器件的真实引脚都必须有明确去向（接入网络或显式 NC），
        # 防止“IR 只写了部分引脚、其余悬空但 ERC/网表没报”的漏画（对齐全页/全引脚人画规范）
        declared_nets = set(expected_pin_net_map(ir))
        declared_nc = {str(x) for x in (ir.get("schematic", {}).get("no_connects") or [])}
        unresolved: list[str] = []
        for comp in sch_raw.get("components") or []:
            des = str(comp.get("designator") or "")
            for pin_num in (comp.get("pins") or {}).keys():
                ref = f"{des}-{pin_num}"
                if ref not in declared_nets and ref not in declared_nc:
                    unresolved.append(ref)
        if unresolved:
            raise DriverError(
                "原理图存在未声明去向的引脚（必须接入 nets 或在 schematic.no_connects 显式标 NC）："
                + "、".join(sorted(unresolved)[:24])
                + (" 等" if len(unresolved) > 24 else "")
                + "；PCB 未导入"
            )
        sch_res = self.sch_analyze_page(session, str(page_uuid), include_netlist=True)
        erc = sch_res["analysis"]
        sch_nets = parse_protel2(sch_res.get("netlist") or "")
        sch_cmp = compare_netlists(expected, sch_nets)
        if erc["errors"] > 0:
            rules = "、".join(f"{k}×{v}" for k, v in (erc.get("by_rule") or {}).items()) or "未知"
            raise DriverError(f"原理图 ERC 未通过：errors={erc['errors']}（{rules}）；写入已中止，PCB 未导入")
        if sch_cmp["mismatches"] > 0:
            raise DriverError(
                "原理图网表与 IR 不一致："
                f"仅 IR 有={sch_cmp['only_sch']}，仅实际有={sch_cmp['only_pcb']}，内容不同={sch_cmp['differing']}；"
                "常见原因是符号引脚坐标变化、导线未接到端点，或引脚↔电源符号的单段导线/跨组导线网络名不一致。PCB 未导入"
            )

        pcb_raw = self._invoke(
            session,
            _inject(_JS_BUILD_PCB, IR_JSON=ir, PCB_NAME=pcb_name),
            timeout_ms=120000,
        )
        # IR 里未声明网络的引脚（显式 NC）对应 PCB 焊盘空网络 ""，比较前统一 None/"" 语义
        expected_pin_nets = {ref: (net or "") for ref, net in expected_pin_net_map(ir).items()}
        actual_pin_nets: dict[str, str] = {}
        for comp in pcb_raw.get("placed") or []:
            des = str(comp.get("designator"))
            for pad in comp.get("pads") or []:
                num = pad.get("number")
                if num is None or str(num) == "":
                    continue
                actual_pin_nets[f"{des}-{num}"] = str(pad.get("net") or "")
        pad_diff = sorted(
            f"{ref}: IR={expected_pin_nets.get(ref)!r} PCB={actual_pin_nets.get(ref)!r}"
            for ref in set(expected_pin_nets) | set(actual_pin_nets)
            if expected_pin_nets.get(ref, "") != actual_pin_nets.get(ref, "")
        )
        if pad_diff:
            raise DriverError("PCB 焊盘网络与 IR 不一致：" + "；".join(pad_diff[:12]))

        pcb_meta = pcb_raw.get("pcb") or {}
        pcb_res = self.pcb_analyze(session, str(pcb_meta.get("uuid")), include_netlist=True)
        pcb_nets = parse_protel2(pcb_res.get("netlist") or "")
        pcb_cmp = compare_netlists(expected, pcb_nets)
        if pcb_cmp["mismatches"] > 0:
            raise DriverError(
                "PCB 网表与 IR 不一致："
                f"仅 IR 有={pcb_cmp['only_sch']}，仅 PCB 有={pcb_cmp['only_pcb']}，内容不同={pcb_cmp['differing']}"
            )
        return {
            "ir_id": ir.get("id"),
            "ir_version": ir.get("version"),
            "schematic": sch_raw,
            "erc": erc,
            "sch_netlist": {
                "nets": {k: sorted(v) for k, v in sch_nets.items()},
                "expected": {k: sorted(v) for k, v in expected.items()},
                "mismatches": 0,
            },
            "pcb": pcb_raw,
            "pre_route_drc": pcb_res["parsed_drc"],
            "pcb_netlist": {
                "nets": {k: sorted(v) for k, v in pcb_nets.items()},
                "expected": {k: sorted(v) for k, v in expected.items()},
                "mismatches": 0,
            },
            "pad_nets_verified": True,
            "recorded_at": utc_now(),
        }

    # ------------------------------------------------------------------ 文档激活
    def activate_document(self, session: str, doc_uuid: str, timeout_ms: int = 30000) -> dict:
        script = _inject(_JS_ACTIVATE_DOC, UUID=doc_uuid, READY_MS=int(timeout_ms))
        return self._invoke(session, script, timeout_ms=timeout_ms + 15000)

    # ------------------------------------------------------------------ ERC / DRC / 网表
    def sch_analyze_page(self, session: str, page_uuid: str, include_netlist: bool = True) -> dict:
        script = _inject(_JS_SCH_ANALYZE, PAGE_UUID=page_uuid, READY_MS=30000, INCLUDE_NET=bool(include_netlist))
        raw = self._invoke(session, script, timeout_ms=60000)
        raw["analysis"] = parse_sch_drc(raw.get("violations") or [])
        return raw

    def pcb_analyze(self, session: str, pcb_uuid: str, include_netlist: bool = True, settle_ms: int = 1500) -> dict:
        script = _inject(_JS_PCB_ANALYZE, PCB_UUID=pcb_uuid, READY_MS=30000, SETTLE_MS=int(settle_ms), INCLUDE_NET=bool(include_netlist))
        raw = self._invoke(session, script, timeout_ms=90000)
        raw["parsed_drc"] = parse_pcb_drc_result(raw.get("drc"), raw.get("mode") or "detailed", raw.get("drcError"))
        return raw

    def collect_d3(self, session: str, board: str | None = None, out_dir: str | Path | None = None) -> dict:
        """采集 ERC + PCB DRC + 原理图↔PCB 网表对比，返回可直接写 verification.json 的证据。"""
        tree = self.wait_project_ready(session, settle_ms=0, wait_ms=8000)
        sel = select_board(tree, board)
        out = Path(out_dir).resolve() if out_dir else None
        if out:
            out.mkdir(parents=True, exist_ok=True)

        all_violations: list = []
        page_summaries: list[dict] = []
        page_nets: list[dict[str, set[str]]] = []
        for i, page in enumerate(sel["schematic"]["pages"], start=1):
            res = self.sch_analyze_page(session, page["uuid"], include_netlist=True)
            all_violations.extend(res.get("violations") or [])
            page_summaries.append({
                "name": page.get("name"), "uuid": page.get("uuid"),
                "errors": res["analysis"]["errors"], "warnings": res["analysis"]["warnings"],
            })
            text = res.get("netlist") or ""
            page_nets.append(parse_protel2(text))
            if out:
                (out / f"sch_netlist_p{i}.net").write_text(text, encoding="utf-8")

        pcb_res = self.pcb_analyze(session, sel["pcb"]["uuid"], include_netlist=True)
        pcb_text = pcb_res.get("netlist") or ""
        if out:
            (out / "pcb_netlist.net").write_text(pcb_text, encoding="utf-8")

        erc = parse_sch_drc(all_violations)
        erc_out = {
            "errors": erc["errors"],
            "warnings": erc["warnings"],
            "fatal_errors": erc["fatal_errors"],
            "by_rule": erc["by_rule"],
            "pages": page_summaries,
            "source": "lceda-pro:sch_Drc.check(true,false,true)（按 type 过滤 fatalError/error）",
        }
        if erc["items"]:
            erc_out["items"] = erc["items"][:20]

        drc = pcb_res["parsed_drc"]
        drc_out = {
            "errors": drc["errors"],
            "warnings": drc["warnings"],
            "passed": drc["passed"],
            "state": drc["state"],
            "incomplete": drc["incomplete"],
            "failed_items": drc["failed_items"],
            "groups": drc["groups"],
            "source": drc["source"],
        }
        if drc.get("error"):
            drc_out["error"] = drc["error"]
        if drc.get("sample"):
            drc_out["sample"] = drc["sample"]

        sch_nets = merge_netlists(*page_nets)
        pcb_nets = parse_protel2(pcb_text)
        cmp = compare_netlists(sch_nets, pcb_nets)
        netlist_out = {
            "sch_nets": cmp["sch_nets"],
            "pcb_nets": cmp["pcb_nets"],
            "mismatches": cmp["mismatches"],
            "only_sch": cmp["only_sch"][:30],
            "only_pcb": cmp["only_pcb"][:30],
            "differing": cmp["differing"][:30],
            "source": "Protel2 网表按网络-引脚对比",
        }
        evidence = {"erc": erc_out, "drc": drc_out, "netlist": netlist_out}
        return {
            "board": sel["board"],
            "pcb": sel["pcb"],
            "pages": page_summaries,
            "erc": erc_out,
            "drc": drc_out,
            "netlist": netlist_out,
            "evidence": evidence,
        }

    # ------------------------------------------------------------------ 导出
    def export_artifacts(self, session: str, out_dir: str | Path, pcb_name: str | None = None,
                         prefix: str = "wishboard", include_3d: bool = False,
                         screenshots_dir: str | Path | None = None) -> dict:
        out = Path(out_dir).expanduser().resolve()
        out.mkdir(parents=True, exist_ok=True)
        script = _inject(
            _JS_EXPORT,
            OUT_DIR=str(out),
            PREFIX=prefix or "wishboard",
            PCB_NAME=pcb_name,
            INCLUDE_3D=bool(include_3d),
        )
        raw = self._invoke(session, script, timeout_ms=180000)
        files_map = raw.get("files") if isinstance(raw.get("files"), dict) else {}
        files: list[dict] = []
        assets: dict[str, str] = {}
        failures: list[str] = []
        for key, info in files_map.items():
            if not isinstance(info, dict):
                continue
            saved = bool(info.get("saved"))
            rel = None
            if info.get("path"):
                p = Path(info["path"])
                if p.is_file() and p.stat().st_size > 0:
                    rel = p.name
                    files.append({"name": p.name, "size": p.stat().st_size, "key": key, "type": info.get("type") or ""})
                    assets[key] = p.name
            if not saved or rel is None:
                failures.append(f"{key}: {info.get('error') or '未写入或文件为空'}")

        bom_summary = None
        bom_path = out / "bom.csv"
        if bom_path.is_file():
            try:
                bom_summary = parse_bom_file(bom_path)
                summary_path = out / "bom_summary.json"
                summary_path.write_text(json.dumps(bom_summary, ensure_ascii=False, indent=2), encoding="utf-8")
                files.append({"name": summary_path.name, "size": summary_path.stat().st_size, "key": "bom_summary", "type": "application/json"})
            except Exception as exc:  # noqa: BLE001
                failures.append(f"bom_summary: {exc}")

        visuals: list[str] = []
        if screenshots_dir:
            shots = Path(screenshots_dir).expanduser().resolve()
            shots.mkdir(parents=True, exist_ok=True)
            for name in ("pcb.png", "schematic.png"):
                src = out / name
                if src.is_file():
                    shutil.copy2(src, shots / name)
                    visuals.append(str(shots / name))
            if (out / "schematic.zip").is_file() and not (out / "schematic.png").is_file():
                # 多页原理图导出为 zip：dashboard 不能直接显示 zip，但保留提示
                visuals.append(str(out / "schematic.zip"))
        return {
            "pcb": raw.get("pcb"),
            "out_dir": str(out),
            "files": files,
            "assets": assets,
            "bom": bom_summary,
            "screenshots": visuals,
            "failures": failures,
            "exported_at": utc_now(),
        }

    # ------------------------------------------------------------------ 自动布线
    def autoroute(self, session: str, pcb_name: str | None = None, mode: str = "keep",
                  timeout_s: int = 180, widths: dict | None = None,
                  screenshot_path: str | Path | None = None,
                  stall_timeout_s: int | None = None) -> dict:
        """按规范调用极速自动布线并量化测量；返回分级结果（不自行重试）。"""
        if mode not in {"keep", "remove"}:
            raise DriverError("mode 只能是 keep 或 remove")
        eff_widths = dict(DEFAULT_AUTOROUTE_WIDTHS)
        if widths:
            for k, v in widths.items():
                if k not in eff_widths:
                    raise DriverError(f"未知线宽键：{k}（可选：{', '.join(eff_widths)}）")
                eff_widths[k] = int(v)
        timeout_ms = int(max(5, timeout_s) * 1000)
        stall_ms = int((stall_timeout_s or min(90, max(20, timeout_s // 2))) * 1000)
        shot = str(Path(screenshot_path).expanduser().resolve()) if screenshot_path else str(
            Path.cwd() / "pcb_autoroute.png"
        )
        Path(shot).parent.mkdir(parents=True, exist_ok=True)
        script = _inject(
            _JS_MEASURE_PCB,
            PCB_NAME=pcb_name,
            WIDTHS=eff_widths,
            MODE=mode,
            TIMEOUT_MS=timeout_ms,
            STALL_MS=stall_ms,
            POLL_MS=int(self.poll_interval_s * 1000),
            SHOT_PATH=shot,
        )
        env = self.client.invoke(session, code=script, timeout_ms=timeout_ms + 30000)
        env.require_ok()
        val = env.value
        if not isinstance(val, dict):
            raise DriverError(f"自动布线返回空值或非对象：{val!r}")
        if val.get("ok") is False:
            raise DriverError(f"自动布线无法启动：{val.get('error') or json.dumps(val, ensure_ascii=False)[:300]}")
        return classify_autoroute(val, widths=eff_widths)

    def measure_current(self, session: str, pcb_name: str | None = None) -> dict:
        """只读量测当前已布线 PCB（飞线/线长/过孔/线宽/DRC），绝不改铜。

        用于人工后处理（如 postroute_polish）之后的最终验收：不要为了拿指标再跑一次
        autoroute，否则官方引擎会把已完成的铜当作待修对象并写回大量冗余导线。
        """
        script = _inject(_JS_MEASURE_CURRENT, PCB_NAME=pcb_name)
        env = self.client.invoke(session, code=script, timeout_ms=120000)
        env.require_ok()
        val = env.value
        if not isinstance(val, dict):
            raise DriverError(f"量测返回空值或非对象：{val!r}")
        if val.get("ok") is False:
            raise DriverError(f"无法量测当前 PCB：{val.get('error') or json.dumps(val, ensure_ascii=False)[:300]}")
        raw = {
            "pcb": val.get("pcb"),
            "job": {"state": "completed", "timed_out": False, "elapsed_ms": 0},
            "before": val.get("measure") or {},
            "after": val.get("measure") or {},
            "drc": val.get("drc") or {},
        }
        res = classify_autoroute(raw)
        res["mode"] = "measure_current"
        res["read_only"] = True
        res["measure"] = res["after"]
        return res


def select_board(tree: dict, board: str | None = None) -> dict:
    """从工程文档树里选择目标板子（名称 / 板子 UUID / PCB 名称均可）。"""
    boards = tree.get("boards") or []
    if not boards:
        raise DriverError("工程里没有板子（文档树为空）")

    def pages_of(b: dict) -> list[dict]:
        schem = b.get("schematic") or {}
        pages = list(schem.get("pages") or [])
        if not pages:
            for s in tree.get("schematics") or []:
                if s.get("uuid") == schem.get("uuid"):
                    pages = list(s.get("pages") or [])
                    break
        return pages

    chosen = None
    if board:
        for b in boards:
            if board in {b.get("name"), b.get("uuid"), (b.get("pcb") or {}).get("name")}:
                chosen = b
                break
        if chosen is None:
            names = ", ".join(str(b.get("name")) for b in boards)
            raise DriverError(f"找不到板子 {board!r}（可选：{names}）")
    else:
        chosen = next((b for b in boards if b.get("pcb") and pages_of(b)), boards[0])
    schem = chosen.get("schematic") or {}
    pages = pages_of(chosen)
    pcb = chosen.get("pcb")
    if not pcb:
        raise DriverError(f"板子 {chosen.get('name')} 没有关联 PCB")
    if not pages:
        raise DriverError(f"板子 {chosen.get('name')} 的原理图没有图页")
    return {
        "board": chosen.get("name"),
        "board_uuid": chosen.get("uuid"),
        "schematic": {"name": schem.get("name"), "uuid": schem.get("uuid"), "pages": pages},
        "pcb": pcb,
    }


# --------------------------------------------------------------------------- 与 RunStore 衔接的高层服务
def _run_session(store: RunStore, run_id: str | None) -> tuple[str, dict, str]:
    rid = store.resolve(run_id)
    state = store.load_state(rid)
    sid = state.get("session_id")
    if not sid:
        raise DriverError("当前运行尚未打开 lceda-pro 会话；请先执行 `wishboard lceda init` 或 MCP `lceda.init`")
    return rid, state, str(sid)


def close_tracked_session(store: RunStore, run_id: str | None = None) -> bool:
    """只关闭侧车自己记录并打开的会话（回滚前调用，避免编辑器双向同步覆盖磁盘）。"""
    rid = store.resolve(run_id)
    state = store.load_state(rid)
    sid = state.get("session_id")
    if not sid:
        return False
    closed = LcedaDriver().close_session(str(sid))
    store.update_state(rid, session_id=None)
    store.append_event(rid, kind="lceda_close", message="已关闭本次运行的 lceda-pro 会话" if closed else "会话已失效，已清除记录")
    return closed


def run_init(store: RunStore, run_id: str | None = None, name: str | None = None) -> dict:
    rid = store.resolve(run_id)
    state = store.load_state(rid)
    driver = LcedaDriver()
    old = state.get("session_id")
    res = driver.init_project(state["workspace"], name=name or "WishBoard", description=state.get("wish") or "")
    if old and old != res["session_id"]:
        driver.close_session(str(old))
    store.update_state(rid, session_id=res["session_id"], project_path=res["project_path"])
    store.append_event(rid, kind="lceda_init", message=f"工程已初始化并打开：{Path(res['project_path']).name}")
    res["run_id"] = rid
    return res


def run_close(store: RunStore, run_id: str | None = None) -> dict:
    rid = store.resolve(run_id)
    state = store.load_state(rid)
    sid = state.get("session_id")
    if not sid:
        return {"run_id": rid, "session_id": None, "closed": False}
    closed = LcedaDriver().close_session(str(sid))
    store.update_state(rid, session_id=None)
    store.append_event(rid, kind="lceda_close", message="已关闭本次运行的 lceda-pro 会话" if closed else "会话已失效，已清除记录")
    return {"run_id": rid, "session_id": sid, "closed": closed}


def run_evidence(store: RunStore, run_id: str | None = None, board: str | None = None) -> dict:
    rid, state, sid = _run_session(store, run_id)
    run_dir = store.run_dir(rid)
    res = LcedaDriver().collect_d3(sid, board=board, out_dir=run_dir / "artifacts")
    from .qa import QAService

    QAService(store).record(res["evidence"], rid)
    store.append_event(
        rid, kind="lceda_evidence",
        message=f"已自动采集 D3 证据：ERC {res['erc']['errors']} 错/{res['erc']['warnings']} 警告，DRC {res['drc']['errors']} 错，网表 {res['netlist']['sch_nets']}↔{res['netlist']['pcb_nets']}（{res['netlist']['mismatches']} 处不符）",
        ok=res["erc"]["errors"] == 0 and res["drc"]["errors"] == 0 and res["netlist"]["mismatches"] == 0,
    )
    res["run_id"] = rid
    return res


def run_export(store: RunStore, run_id: str | None = None, board: str | None = None,
               prefix: str = "wishboard", include_3d: bool = False) -> dict:
    rid, state, sid = _run_session(store, run_id)
    run_dir = store.run_dir(rid)
    res = LcedaDriver().export_artifacts(
        sid, run_dir / "artifacts", pcb_name=board, prefix=prefix,
        include_3d=include_3d, screenshots_dir=run_dir / "screenshots",
    )
    store.append_event(
        rid, kind="lceda_export",
        message=f"已导出 {len(res['files'])} 个文件（含制造文件与渲染图，失败项 {len(res['failures'])}）",
        artifacts=[f["name"] for f in res["files"]],
    )
    res["run_id"] = rid
    return res


def run_build(store: RunStore, run_id: str | None = None, circuit: str | None = None,
              board: str | None = None, checkpoint: bool = True, ir: dict | None = None,
              ir_source: str | None = None) -> dict:
    """按结构化 IR 在本次运行的空骨架工程上写入原理图，并做写后 netlist/ERC 对账。

    IR 可来自外部（`ir` 参数，CLI `--ir` / MCP `ir`）或内置 `minimal_blinky`；无论来源，
    写入前都先经 `validate_ir`，写入后由驱动做全引脚去向强校验、ERC 与双边网表对账。
    """
    if ir is not None:
        if circuit:
            raise DriverError("circuit 与 ir 只能二选一")
        if not isinstance(ir, dict):
            raise DriverError("ir 必须是 JSON 对象")
        try:
            ir = require_valid(ir)
        except CircuitError as exc:
            raise DriverError(str(exc)) from exc
        source_note = f"自定义 IR（{ir_source}）" if ir_source else "自定义 IR"
    else:
        circuit = circuit or "minimal_blinky"
        if circuit != "minimal_blinky":
            raise DriverError(f"未知的内置电路：{circuit}（当前支持：minimal_blinky；也可用 --ir / ir 传入外部 IR）")
        ir = minimal_blinky_ir()
        errors = validate_ir(ir)
        if errors:
            raise DriverError("内置电路 IR 校验失败：" + "；".join(errors))
        source_note = f"内置 `{circuit}`"

    rid, _state, sid = _run_session(store, run_id)
    ckpt_name = None
    if checkpoint:
        try:
            ckpt_name = CheckpointManager(store).create(
                rid, label="pre_build", note=f"{source_note} 写入前（空骨架）"
            )["name"]
        except CheckpointError:
            ckpt_name = None
    res = LcedaDriver().build_minimal(sid, ir=ir, pcb_name=board)
    res["checkpoint_before"] = ckpt_name
    res["run_id"] = rid
    art = store.run_dir(rid) / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    (art / "circuit_ir.json").write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
    (art / "build.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    from .qa import QAService

    QAService(store).record({
        "erc": {"errors": res["erc"]["errors"], "warnings": res["erc"]["warnings"]},
        "netlist": {
            "sch_nets": len(res["sch_netlist"]["nets"]),
            "pcb_nets": len(res["pcb_netlist"]["nets"]),
            "mismatches": 0,
        },
    }, rid)
    ir_label = str(ir.get("id") or ("minimal_blinky" if circuit else "custom"))
    msg = (
        f"已按 IR `{ir_label}` 写入原理图：{len(ir['components'])} 器件/{len(ir['nets'])} 网络，"
        f"ERC {res['erc']['errors']} 错/{res['erc']['warnings']} 警告；"
        f"PCB 已导入并布局 {len(res['pcb'].get('placed') or [])} 器件"
    )
    store.append_event(rid, kind="lceda_build", message=msg, ok=True)
    return res


def run_autoroute(store: RunStore, run_id: str | None = None, board: str | None = None,
                  mode: str = "keep", timeout_s: int = 180, widths: dict | None = None,
                  checkpoint: bool = True) -> dict:
    rid, state, sid = _run_session(store, run_id)
    run_dir = store.run_dir(rid)
    art = run_dir / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    ckpt_name = None
    if checkpoint:
        try:
            ck = CheckpointManager(store).create(rid, label="pre_autoroute", note=f"自动布线前（mode={mode}）")
            ckpt_name = ck["name"]
        except CheckpointError:
            ckpt_name = None
    shot = art / "pcb_autoroute.png"
    res = LcedaDriver().autoroute(
        sid, pcb_name=board, mode=mode, timeout_s=timeout_s, widths=widths,
        screenshot_path=shot,
    )
    res["checkpoint_before"] = ckpt_name
    res["run_id"] = rid
    (art / "autoroute.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    # 渲染图同步进旁观截图目录（供驾驶舱显示与智能体目视检查）
    shot_copy = None
    if shot.is_file():
        shots = run_dir / "screenshots"
        shots.mkdir(parents=True, exist_ok=True)
        dst = shots / "pcb_autoroute.png"
        shutil.copy2(shot, dst)
        shot_copy = str(dst)
    res["screenshot"] = shot_copy or res.get("screenshot")

    from .qa import QAService

    summary = {
        "status": res["status"],
        "reasons": res["reasons"],
        "job_id": res["job"].get("jobId"),
        "job_state": res["job"].get("state"),
        "elapsed_ms": res["job"].get("elapsed_ms"),
        "drc_errors": res["drc"]["errors"],
        "unrouted_before": res["before"]["ratlines"],
        "unrouted_after": res["after"]["ratlines"],
        "via_count": res["after"]["vias"],
        "widths_mil": res["widths_mil"],
        "checkpoint_before": ckpt_name,
        "screenshot": res["screenshot"],
        "recorded_at": res["recorded_at"],
    }
    QAService(store).record({"autoroute": summary}, rid)
    msg = (f"自动布线 {res['status']}：{res['job'].get('elapsed_ms')}ms，"
           f"飞线 {res['before']['ratlines']}→{res['after']['ratlines']}，DRC {res['drc']['errors']} 错")
    if res["reasons"]:
        msg += "；" + "；".join(res["reasons"])
    store.append_event(rid, kind="lceda_autoroute", message=msg, ok=res["status"] == "pass")
    return res


def run_measure(store: RunStore, run_id: str | None = None, board: str | None = None) -> dict:
    """只读量测当前布线状态并落盘 artifacts/route_measure.json（不改板、不触发自动布线）。"""
    rid, _state, sid = _run_session(store, run_id)
    res = LcedaDriver().measure_current(sid, pcb_name=board)
    res["run_id"] = rid
    art = store.run_dir(rid) / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    (art / "route_measure.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    store.append_event(
        rid, kind="lceda_measure",
        message=f"只读量测：{res['status']}，飞线 {res['after']['ratlines']}，DRC errors={res['drc']['errors']}",
        ok=res["status"] == "pass",
    )
    return res