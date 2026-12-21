"""QA：报告（Q1–Q6 留档检查 + D1–D5 证据检查）、校验证据记录、检查点 diff、交付物打包导出。

D 系列规则的可判定前提是本次运行目录下的 ``verification.json``（由 AI 在
ERC / DRC / 网表比对 / 板级核对 / BOM 核对之后，通过 ``wishboard qa record``
或 MCP ``qa.record`` 写入）。证据缺失时对应检查给 ``warn``，不会假装通过。
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .checkpoint import CheckpointManager
from .kb import load_rules
from .runstore import RunStore, utc_now


class QAError(RuntimeError):
    pass


_MISSING = object()

_DEFAULT_TITLES = {
    "D1": "原理图与手册/参考设计连接一致，电源树、电平、引脚复用、I2C 地址检查通过",
    "D2": "连接器靠边、安装孔在位、模组天线净空、去耦就近、线宽分级",
    "D3": "ERC 0 错、DRC 0 错、原理图与 PCB 网表一致",
    "D4": "BOM 料号可查、有替代料、成本在预算内",
    "D5": "英雄板实板点亮并留档证据",
}

# spec budget_cny 枚举 → 数值上限（None 表示不设上限）
_BUDGET_CAP: dict[str, float | None] = {
    "under_20": 20.0,
    "20_50": 50.0,
    "50_100": 100.0,
    "100_plus": None,
}


# --------------------------------------------------------------------------- 校验证据
def verification_path(run_dir: Path) -> Path:
    return Path(run_dir) / "verification.json"


def load_verification(run_dir: Path) -> dict:
    p = verification_path(run_dir)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def merge_verification(run_dir: Path, payload: dict) -> dict:
    """把新证据深合并进 verification.json 并落盘。"""
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    merged = _deep_merge(load_verification(run_dir), payload)
    merged["version"] = 1
    merged["updated_at"] = utc_now()
    p = verification_path(run_dir)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return merged


def _evidence_sections(evidence: dict) -> list[str]:
    return sorted(
        str(k) for k in evidence
        if k not in {"version", "updated_at"} and not str(k).startswith("_")
    )


def _get_dotted(data: Any, key: str) -> Any:
    cur: Any = data
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _MISSING
        cur = cur[part]
    return cur


def _as_list(v: Any) -> list:
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v]


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class QAService:
    def __init__(self, store: RunStore):
        self.store = store
        self.ckpt = CheckpointManager(store)

    # ------------------------------------------------------------------ 证据记录
    def record(self, payload: dict, run_id: str | None = None) -> dict:
        """记录/合并一次校验证据（ERC/DRC/网表/板级/BOM/实板），供 D1–D5 判定。"""
        if not isinstance(payload, dict) or not payload:
            raise QAError("证据必须是非空 JSON 对象")
        rid = self.store.resolve(run_id)
        run_dir = self.store.run_dir(rid)
        merged = merge_verification(run_dir, payload)
        sections = _evidence_sections({k: v for k, v in payload.items()})
        self.store.append_event(rid, kind="verify_record", message=f"已记录校验证据：{', '.join(sections) or '（空）'}")
        return {
            "run_id": rid,
            "file": str(verification_path(run_dir)),
            "updated_at": merged.get("updated_at"),
            "sections": _evidence_sections(merged),
        }

    # ------------------------------------------------------------------ 报告
    def report(self, run_id: str | None = None) -> dict:
        rid = self.store.resolve(run_id)
        state = self.store.load_state(rid)
        run_dir = self.store.run_dir(rid)
        checks: list[dict] = []

        def add(cid: str, title: str, status: str, detail: str) -> None:
            checks.append({"id": cid, "title": title, "status": status, "detail": detail})

        # Q1 状态与工作区
        ws = Path(state.get("workspace", ""))
        add("Q1", "运行状态可读、工作区存在", "pass" if ws.is_dir() else "fail", str(ws))

        # Q2 检查点
        ckpts = self.ckpt.list(rid)
        add("Q2", "已有里程碑检查点", "pass" if ckpts else "warn",
            f"{len(ckpts)} 个" + (f"，最新 {ckpts[-1]['name']}" if ckpts else "（尚无检查点）"))

        # Q3 需求规格完备性
        spec_rel = state.get("spec_file")
        spec_path = Path(spec_rel) if spec_rel else None
        if spec_path and not spec_path.is_absolute():
            spec_path = run_dir / spec_path
        spec: dict | None = None
        spec_error: str | None = None
        if spec_path and spec_path.is_file():
            try:
                spec = json.loads(spec_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                spec_error = str(exc)
        if isinstance(spec, dict):
            from .spec import check_conflicts, completeness

            comp = completeness(spec)
            conflicts = check_conflicts(spec)
            if comp["complete"] and not conflicts:
                add("Q3", "BoardSpec 充分性门（A 类字段无缺失）", "pass", f"{comp['resolved']}/{comp['total']}")
            else:
                add("Q3", "BoardSpec 充分性门（A 类字段无缺失）", "fail",
                    f"缺 {comp['missing']}；冲突 {[c['id'] for c in conflicts]}")
        elif spec_error:
            add("Q3", "BoardSpec 充分性门（A 类字段无缺失）", "fail", f"spec.json 不是合法 JSON：{spec_error}")
            spec = None
        else:
            add("Q3", "BoardSpec 充分性门（A 类字段无缺失）", "warn", "尚未关联 spec 文件")
            spec = None

        # Q4 事件流可解析 + 失败事件统计
        events_file = run_dir / "events.jsonl"
        events: list[dict] = []
        broken = 0
        if events_file.is_file():
            for line in events_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    broken += 1
        add("Q4", "事件流完整可解析", "pass" if broken == 0 and events else ("warn" if broken == 0 else "fail"),
            f"{len(events)} 条事件，{broken} 条损坏")

        # Q5 交付物（artifacts）
        art_dir = run_dir / "artifacts"
        arts = sorted([p.name for p in art_dir.iterdir() if p.is_file()]) if art_dir.is_dir() else []
        add("Q5", "已导出制造/交付文件", "pass" if arts else "warn",
            f"{len(arts)} 个文件：{', '.join(arts[:10])}" if arts else "artifacts/ 为空（尚未导出）")

        # Q6 可行性定级
        grade = state.get("grade")
        add("Q6", "可行性定级（A/B/C）", "pass" if grade else "warn", grade or "未定级")

        # D1–D5 证据检查
        rules = self._rules()
        ev_path = verification_path(run_dir)
        evidence = load_verification(run_dir)
        d_results = [
            ("D1", self._check_d1(spec, evidence)),
            ("D2", self._check_d2(spec, evidence)),
            ("D3", self._check_d3(evidence)),
            ("D4", self._check_d4(spec, evidence)),
            ("D5", self._check_d5(evidence)),
        ]
        for cid, (status, detail) in d_results:
            add(cid, self._title(rules, cid), status, detail)

        overall = "pass" if all(c["status"] == "pass" for c in checks) else (
            "fail" if any(c["status"] == "fail" for c in checks) else "warn"
        )
        # 下单就绪：Q1–Q6 + D1–D4 全通过且定级 A；D5 未验证（warn）不阻塞，但 D5 记为失败会阻塞
        d5_failed = any(c["id"] == "D5" and c["status"] == "fail" for c in checks)
        order_ready = (
            grade == "A"
            and not d5_failed
            and all(c["status"] == "pass" for c in checks if c["id"] != "D5")
        )
        report = {
            "run_id": rid,
            "title": state.get("title"),
            "wish": state.get("wish"),
            "stage": state.get("stage"),
            "grade": grade,
            "overall": overall,
            "order_ready": order_ready,
            "checks": checks,
            "verification": {
                "file": ev_path.name,
                "present": ev_path.is_file(),
                "updated_at": evidence.get("updated_at"),
                "sections": _evidence_sections(evidence),
            },
            "checkpoint_count": len(ckpts),
            "artifact_count": len(arts),
            "event_count": len(events),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        md = self._render_markdown(report)
        (run_dir / "report.md").write_text(md, encoding="utf-8")
        (run_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        self.store.append_event(rid, kind="qa_report", message=f"QA 报告已生成：{overall}（下单就绪：{'是' if order_ready else '否'}）")
        report["markdown"] = md
        return report

    @staticmethod
    def _render_markdown(report: dict) -> str:
        icon = {"pass": "✅", "warn": "⚠️", "fail": "❌"}
        ver = report.get("verification") or {}
        lines = [
            f"# QA 报告 · {report['title'] or report['run_id']}",
            "",
            f"- 运行：`{report['run_id']}`",
            f"- 愿望：{report['wish'] or '—'}",
            f"- 阶段：{report['stage']}",
            f"- 定级：{report['grade'] or '未定级'}",
            f"- 总结论：**{report['overall']}**",
            f"- 下单就绪：**{'是' if report.get('order_ready') else '否'}**（Q1–Q6 与 D1–D4 全通过且定级 A；D5 实板点亮为下单后验证）",
            f"- 校验证据：{ver.get('updated_at') or '未记录'}（{', '.join(ver.get('sections') or []) or '无'}）",
            f"- 生成时间：{report['generated_at']}",
            "",
            "| 检查项 | 结果 | 说明 |",
            "|---|---|---|",
        ]
        for c in report["checks"]:
            lines.append(f"| {c['id']} {c['title']} | {icon.get(c['status'], '•')} {c['status']} | {c['detail']} |")
        lines += [
            "",
            f"- 检查点数：{report['checkpoint_count']}",
            f"- 交付物数：{report['artifact_count']}",
            f"- 事件数：{report['event_count']}",
            "",
        ]
        return "\n".join(lines)

    # ------------------------------------------------------------------ D 系列规则
    @staticmethod
    def _rules() -> dict[str, dict]:
        try:
            return {r.get("id"): r for r in load_rules().get("rules", []) if isinstance(r, dict)}
        except Exception:  # noqa: BLE001
            return {}

    @staticmethod
    def _title(rules: dict[str, dict], cid: str) -> str:
        r = rules.get(cid) or {}
        return r.get("title") or _DEFAULT_TITLES.get(cid, cid)

    @staticmethod
    def _eval_reqs(reqs: list[dict], evidence: dict) -> tuple[str, str]:
        passed: list[str] = []
        missing: list[str] = []
        failed: list[str] = []
        for r in reqs:
            val = _get_dotted(evidence, r["key"])
            if val is _MISSING:
                missing.append(f"{r['label']}[{r['key']}]")
            elif r["test"](val):
                passed.append(r["label"])
            else:
                shown = json.dumps(val, ensure_ascii=False) if isinstance(val, (list, dict)) else repr(val)
                failed.append(f"{r['label']}（{r['key']}={shown}，期望 {r['expect']}）")
        if failed:
            status = "fail"
        elif missing:
            status = "warn"
        else:
            status = "pass"
        parts: list[str] = []
        if failed:
            parts.append(f"未通过 {len(failed)} 项：{'；'.join(failed)}")
        if missing:
            parts.append(f"缺证据 {len(missing)} 项：{'、'.join(missing)}（用 `wishboard qa record` 或 MCP `qa.record` 记录）")
        if status == "pass":
            parts.append(f"{len(passed)} 项全部通过：{'、'.join(passed)}")
        return status, "；".join(parts)

    def _check_d1(self, spec: dict | None, evidence: dict) -> tuple[str, str]:
        if not spec:
            return "warn", "尚未关联 spec 文件，无法触发 D1 规格驱动检查"
        f = spec.get("fields", {})
        power = f.get("power.input")
        interfaces = _as_list(f.get("interfaces"))
        reqs: list[dict] = []
        if power in {"usb_c_5v", "li_ion_battery"} or "usb_power" in interfaces:
            reqs.append({"key": "board.usb_cc_pulldown_5k1", "label": "USB-C 受电 CC 5.1k 下拉",
                         "test": lambda v: v is True, "expect": "true"})
        if power == "li_ion_battery":
            reqs.append({"key": "board.lipo_charger_present", "label": "锂电池充电管理电路",
                         "test": lambda v: v is True, "expect": "true"})
        periph = set(_as_list(f.get("peripherals")))
        if periph & {"sht3x_temp_humidity", "oled_i2c"}:
            reqs.append({"key": "board.i2c_pullups_present", "label": "I2C 上拉",
                         "test": lambda v: v is True, "expect": "true"})
            reqs.append({"key": "board.i2c_address_conflict", "label": "I2C 地址无冲突",
                         "test": lambda v: v is False, "expect": "false"})
        if not reqs:
            return "warn", "当前规格未触发 D1 最小规则集（覆盖范围：USB-C CC 下拉、锂电充电管理、I2C 上拉与地址）"
        return self._eval_reqs(reqs, evidence)

    def _check_d2(self, spec: dict | None, evidence: dict) -> tuple[str, str]:
        if not spec:
            return "warn", "尚未关联 spec 文件，无法触发 D2 规格驱动检查"
        f = spec.get("fields", {})
        reqs: list[dict] = [
            {"key": "board.connectors_on_edge", "label": "连接器靠边", "test": lambda v: v is True, "expect": "true"},
            {"key": "board.decoupling_near_pins", "label": "去耦就近", "test": lambda v: v is True, "expect": "true"},
            {"key": "board.trace_widths_ok", "label": "线宽分级", "test": lambda v: v is True, "expect": "true"},
        ]
        holes_map = {"2x_m2.5": 2, "4x_m2.5": 4, "4x_m3": 4}
        mounting = f.get("mechanical.mounting")
        if mounting in holes_map:
            need = holes_map[mounting]
            reqs.append({
                "key": "board.mounting_holes",
                "label": f"安装孔 ≥{need} 个",
                "test": lambda v, n=need: _is_int(v) and v >= n,
                "expect": f">={need}",
            })
        if f.get("mcu") in {"esp32_c3_mini", "esp32_s3"}:
            reqs.append({"key": "board.antenna_keepout", "label": "模组天线净空",
                         "test": lambda v: v is True, "expect": "true"})
        m = re.search(r"(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)", str(f.get("mechanical.size_max_mm") or ""))
        if m:
            a, b = sorted((float(m.group(1)), float(m.group(2))))

            def _fits(v, a=a, b=b) -> bool:
                if not isinstance(v, (list, tuple)) or len(v) != 2:
                    return False
                if not all(_is_num(x) for x in v):
                    return False
                x, y = sorted((float(v[0]), float(v[1])))
                return x <= a and y <= b

            reqs.append({
                "key": "board.outline_mm",
                "label": f"外形不超 {m.group(1)}x{m.group(2)}mm",
                "test": _fits,
                "expect": f"<= {m.group(1)}x{m.group(2)}",
            })
        return self._eval_reqs(reqs, evidence)

    @staticmethod
    def _check_d3(evidence: dict) -> tuple[str, str]:
        erc = evidence.get("erc") if isinstance(evidence.get("erc"), dict) else None
        drc = evidence.get("drc") if isinstance(evidence.get("drc"), dict) else None
        net = evidence.get("netlist") if isinstance(evidence.get("netlist"), dict) else None
        missing: list[str] = []
        failed: list[str] = []
        ok_bits: list[str] = []

        e_err = erc.get("errors") if erc else None
        if not _is_int(e_err):
            missing.append("erc.errors")
        elif e_err != 0:
            failed.append(f"ERC 错误 {e_err} 个")
        else:
            ok_bits.append("ERC 0 错")

        d_err = drc.get("errors") if drc else None
        if not _is_int(d_err):
            missing.append("drc.errors")
        elif d_err != 0:
            failed.append(f"DRC 错误 {d_err} 个")
        else:
            ok_bits.append("DRC 0 错")

        sch_n = net.get("sch_nets") if net else None
        pcb_n = net.get("pcb_nets") if net else None
        mis = net.get("mismatches") if net else None
        net_ok = True
        if not (_is_int(sch_n) and _is_int(pcb_n)):
            missing.append("netlist.sch_nets/pcb_nets")
            net_ok = False
        elif sch_n <= 0 or pcb_n <= 0:
            failed.append(f"网表网络数为 0（原理图 {sch_n} / PCB {pcb_n}），工程尚未成型")
            net_ok = False
        elif sch_n != pcb_n:
            failed.append(f"网表网络数不一致（原理图 {sch_n} / PCB {pcb_n}）")
            net_ok = False
        if not _is_int(mis):
            missing.append("netlist.mismatches")
            net_ok = False
        elif mis != 0:
            failed.append(f"原理图↔PCB 网表不符 {mis} 处")
            net_ok = False
        if net_ok:
            ok_bits.append(f"网表 {sch_n}↔{pcb_n} 一致（0 处不符）")

        if failed:
            detail = "；".join(failed)
            if missing:
                detail += f"；另缺证据：{'、'.join(missing)}"
            return "fail", detail
        if missing:
            return "warn", f"缺证据：{'、'.join(missing)}（用 `wishboard qa record` 或 MCP `qa.record` 记录 ERC/DRC/网表比对结果）"
        return "pass", " / ".join(ok_bits)

    def _check_d4(self, spec: dict | None, evidence: dict) -> tuple[str, str]:
        bom = evidence.get("bom") if isinstance(evidence.get("bom"), dict) else None
        if not bom:
            return "warn", "缺证据 bom（用 `wishboard qa record` 或 MCP `qa.record` 记录 BOM 核对结果）"
        failed: list[str] = []
        missing: list[str] = []

        all_lcsc = bom.get("all_lcsc")
        if all_lcsc is None:
            missing.append("bom.all_lcsc")
        elif all_lcsc is not True:
            failed.append("存在非立创商城可购料号")

        unavailable = bom.get("unavailable")
        if unavailable is None:
            missing.append("bom.unavailable")
        elif _as_list(unavailable):
            failed.append(f"缺货/不可购：{', '.join(map(str, _as_list(unavailable)[:5]))}")

        alts = bom.get("alternatives")
        if alts is None:
            missing.append("bom.alternatives")
        elif not alts:
            failed.append("关键料号没有替代料")

        budget = bom.get("budget_cny")
        if budget is None and spec:
            budget = _BUDGET_CAP.get(spec.get("fields", {}).get("budget_cny"))
        cost = bom.get("cost_cny")
        if not _is_num(cost):
            missing.append("bom.cost_cny")
        elif budget is not None and cost > float(budget) + 1e-9:
            failed.append(f"BOM 成本 {cost} 元超出预算 {budget} 元")

        if failed:
            detail = "；".join(failed)
            if missing:
                detail += f"；另缺证据：{'、'.join(missing)}"
            return "fail", detail
        if missing:
            return "warn", f"缺证据：{'、'.join(missing)}（用 `wishboard qa record` 或 MCP `qa.record` 记录）"
        cap = f"（预算 {budget} 元）" if budget is not None else ""
        return "pass", f"BOM 全为可购立创料号、有替代料、成本 {cost} 元{cap}"

    @staticmethod
    def _check_d5(evidence: dict) -> tuple[str, str]:
        up = evidence.get("bringup") if isinstance(evidence.get("bringup"), dict) else None
        note = str(up.get("note") or "").strip() if up else ""
        if not up or "lit" not in up:
            return "warn", "未留档实板点亮证据（D5 属人工/L3 级别，下单后可补）"
        if up.get("lit") is True:
            return "pass", "实板点亮已留档" + (f"：{note}" if note else "")
        return "fail", "实板点亮未通过或记录为 false" + (f"：{note}" if note else "")

    # ------------------------------------------------------------------ diff
    def diff(self, run_id: str | None, a: str, b: str) -> dict:
        rid = self.store.resolve(run_id)
        ma = self.ckpt.load(rid, a)
        mb = self.ckpt.load(rid, b)
        fa, fb = ma.get("files", {}), mb.get("files", {})
        added = sorted(k for k in fb if k not in fa)
        removed = sorted(k for k in fa if k not in fb)
        changed = sorted(k for k in fa if k in fb and fa[k].get("sha256") != fb[k].get("sha256"))
        return {
            "run_id": rid,
            "a": ma["name"],
            "b": mb["name"],
            "added": added,
            "removed": removed,
            "changed": changed,
            "identical": not (added or removed or changed),
        }

    # ------------------------------------------------------------------ export
    def export(self, run_id: str | None = None, out_dir: str | Path | None = None) -> dict:
        rid = self.store.resolve(run_id)
        run_dir = self.store.run_dir(rid)
        state = self.store.load_state(rid)
        out_root = Path(out_dir).resolve() if out_dir else (self.store.home / "exports" / rid)
        if out_root.exists():
            shutil.rmtree(out_root)
        out_root.mkdir(parents=True, exist_ok=True)

        copied: list[str] = []
        art_dir = run_dir / "artifacts"
        if art_dir.is_dir():
            for p in art_dir.iterdir():
                if p.is_file():
                    shutil.copy2(p, out_root / p.name)
                    copied.append(p.name)

        # 附带报告、规格与校验证据
        report = self.report(rid)
        (out_root / "REPORT.md").write_text(report["markdown"], encoding="utf-8")
        copied.append("REPORT.md")
        spec_rel = state.get("spec_file")
        spec_path = Path(spec_rel) if spec_rel else None
        if spec_path and not spec_path.is_absolute():
            spec_path = run_dir / spec_path
        if spec_path and spec_path.is_file():
            shutil.copy2(spec_path, out_root / "spec.json")
            copied.append("spec.json")
        ev_path = verification_path(run_dir)
        if ev_path.is_file():
            shutil.copy2(ev_path, out_root / "verification.json")
            copied.append("verification.json")
        shots = run_dir / "screenshots"
        if shots.is_dir() and any(shots.iterdir()):
            shutil.copytree(shots, out_root / "screenshots")
            copied.append("screenshots/")

        zip_path = out_root.with_suffix(".zip")
        if zip_path.exists():
            zip_path.unlink()
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(out_root.rglob("*")):
                if p.is_file():
                    zf.write(p, p.relative_to(out_root).as_posix())
        self.store.append_event(rid, kind="export", message=f"已打包导出：{zip_path.name}", path=str(zip_path))
        return {"run_id": rid, "dir": str(out_root), "zip": str(zip_path), "files": copied}