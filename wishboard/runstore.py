"""运行（run）状态存储、事件遥测流与暂停标记。

目录结构（默认位于 <cwd>/.wishboard，可用 WISHBOARD_HOME 覆盖）：

    .wishboard/
      current_run                 当前 run id
      runs/<run_id>/
        state.json                运行状态
        events.jsonl              事件流（时间线 / 遥测 / 黑匣子）
        checkpoints/              检查点快照
        artifacts/                生成物（Gerber、BOM、渲染图等）
        screenshots/              阶段截图
        report.md                 QA 报告（生成后）
"""

from __future__ import annotations

import json
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import home_dir


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunNotFoundError(KeyError):
    pass


class RunStore:
    def __init__(self, home: str | Path | None = None):
        self.home = Path(home).resolve() if home else home_dir()
        self.runs_dir = self.home / "runs"

    # ------------------------------------------------------------------ 创建与查询
    def new_run(self, title: str = "untitled", wish: str = "", workspace: str | None = None) -> dict:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        run_id = f"{stamp}-{secrets.token_hex(3)}"
        run_dir = self.runs_dir / run_id
        for sub in ("checkpoints", "artifacts", "screenshots"):
            (run_dir / sub).mkdir(parents=True, exist_ok=True)
        ws = Path(workspace).expanduser().resolve() if workspace else (self.home / "work" / run_id)
        ws.mkdir(parents=True, exist_ok=True)
        state: dict[str, Any] = {
            "id": run_id,
            "title": title,
            "wish": wish,
            "status": "running",
            "stage": "started",
            "grade": None,
            "paused": False,
            "workspace": str(ws),
            "session_id": None,
            "spec_file": None,
            "checkpoints": [],
            "latest_checkpoint": None,
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        self._write_state(run_id, state)
        (run_dir / "events.jsonl").write_text("", encoding="utf-8")
        (self.home / "current_run").write_text(run_id, encoding="utf-8")
        self.append_event(run_id, kind="run_created", message=f"新建运行：{title}", title=title, wish=wish)
        return state

    def current_run_id(self) -> str | None:
        cur = self.home / "current_run"
        if cur.is_file():
            rid = cur.read_text(encoding="utf-8").strip()
            if rid and (self.runs_dir / rid / "state.json").is_file():
                return rid
        runs = self.list_runs()
        return runs[0]["id"] if runs else None

    def resolve(self, run_id: str | None = None) -> str:
        rid = run_id or self.current_run_id()
        if not rid:
            raise RunNotFoundError("尚无运行记录，请先执行 `wishboard run start` 或调用 drive.start")
        if not (self.runs_dir / rid / "state.json").is_file():
            raise RunNotFoundError(f"找不到运行：{rid}")
        return rid

    def run_dir(self, run_id: str | None = None) -> Path:
        return self.runs_dir / self.resolve(run_id)

    def load_state(self, run_id: str | None = None) -> dict:
        rid = self.resolve(run_id)
        return json.loads((self.runs_dir / rid / "state.json").read_text(encoding="utf-8"))

    def _write_state(self, run_id: str, state: dict) -> None:
        path = self.runs_dir / run_id / "state.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def update_state(self, run_id: str | None = None, **fields: Any) -> dict:
        rid = self.resolve(run_id)
        state = self.load_state(rid)
        state.update(fields)
        state["updated_at"] = utc_now()
        self._write_state(rid, state)
        return state

    def list_runs(self) -> list[dict]:
        if not self.runs_dir.is_dir():
            return []
        items: list[dict] = []
        for d in self.runs_dir.iterdir():
            sp = d / "state.json"
            if sp.is_file():
                try:
                    items.append(json.loads(sp.read_text(encoding="utf-8")))
                except Exception:  # noqa: BLE001
                    continue
        items.sort(key=lambda s: s.get("created_at", ""), reverse=True)
        return items

    # ------------------------------------------------------------------ 事件流
    def append_event(self, run_id: str | None, kind: str, message: str = "", **fields: Any) -> dict:
        rid = self.resolve(run_id)
        state = self.load_state(rid)
        event: dict[str, Any] = {
            "ts": utc_now(),
            "run_id": rid,
            "kind": kind,
            "stage": fields.pop("stage", state.get("stage")),
            "message": message,
        }
        for k, v in fields.items():
            if v is not None:
                event[k] = v
        path = self.runs_dir / rid / "events.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        state["updated_at"] = event["ts"]
        self._write_state(rid, state)
        return event

    def read_events(self, run_id: str | None = None, since: int = 0) -> list[dict]:
        rid = self.resolve(run_id)
        path = self.runs_dir / rid / "events.jsonl"
        if not path.is_file():
            return []
        events: list[dict] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return events[since:]

    # ------------------------------------------------------------------ 阶段 / 暂停
    def set_stage(self, run_id: str | None, stage: str) -> dict:
        rid = self.resolve(run_id)
        self.update_state(rid, stage=stage)
        self.append_event(rid, kind="stage", message=f"进入阶段：{stage}", stage=stage)
        return self.load_state(rid)

    def set_paused(self, run_id: str | None, paused: bool = True) -> dict:
        rid = self.resolve(run_id)
        state = self.update_state(rid, paused=paused)
        self.append_event(rid, kind="control", message="已暂停（当前原子操作结束后生效）" if paused else "已继续")
        return state

    def set_grade(self, run_id: str | None, grade: str) -> dict:
        rid = self.resolve(run_id)
        state = self.update_state(rid, grade=grade)
        self.append_event(rid, kind="grade", message=f"可行性定级：{grade}")
        return state

    def clean(self) -> None:
        """删除所有运行数据（谨慎，仅测试或重置用）。"""
        if self.home.exists():
            shutil.rmtree(self.home)