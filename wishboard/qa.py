"""QA：报告、检查点 diff、交付物打包导出。"""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .checkpoint import CheckpointManager, snapshot_manifest
from .runstore import RunStore


class QAError(RuntimeError):
    pass


class QAService:
    def __init__(self, store: RunStore):
        self.store = store
        self.ckpt = CheckpointManager(store)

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
        if spec_path and spec_path.is_file():
            from .spec import check_conflicts, completeness

            spec = json.loads(spec_path.read_text(encoding="utf-8"))
            comp = completeness(spec)
            conflicts = check_conflicts(spec)
            if comp["complete"] and not conflicts:
                add("Q3", "BoardSpec 充分性门（A 类字段无缺失）", "pass", f"{comp['resolved']}/{comp['total']}")
            else:
                add("Q3", "BoardSpec 充分性门（A 类字段无缺失）", "fail",
                    f"缺 {comp['missing']}；冲突 {[c['id'] for c in conflicts]}")
        else:
            add("Q3", "BoardSpec 充分性门（A 类字段无缺失）", "warn", "尚未关联 spec 文件")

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

        overall = "pass" if all(c["status"] == "pass" for c in checks) else (
            "fail" if any(c["status"] == "fail" for c in checks) else "warn"
        )
        report = {
            "run_id": rid,
            "title": state.get("title"),
            "wish": state.get("wish"),
            "stage": state.get("stage"),
            "grade": grade,
            "overall": overall,
            "checks": checks,
            "checkpoint_count": len(ckpts),
            "artifact_count": len(arts),
            "event_count": len(events),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        md = self._render_markdown(report)
        (run_dir / "report.md").write_text(md, encoding="utf-8")
        (run_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        self.store.append_event(rid, kind="qa_report", message=f"QA 报告已生成：{overall}")
        report["markdown"] = md
        return report

    @staticmethod
    def _render_markdown(report: dict) -> str:
        icon = {"pass": "✅", "warn": "⚠️", "fail": "❌"}
        lines = [
            f"# QA 报告 · {report['title'] or report['run_id']}",
            "",
            f"- 运行：`{report['run_id']}`",
            f"- 愿望：{report['wish'] or '—'}",
            f"- 阶段：{report['stage']}",
            f"- 定级：{report['grade'] or '未定级'}",
            f"- 总结论：**{report['overall']}**",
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

        # 附带报告与规格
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