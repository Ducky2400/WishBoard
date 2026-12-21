"""看门狗：独立于模型的结构性检查，发现退化并在时间线上报警。

默认做离线检查（状态、工作区、检查点、事件流可解析）。
如果注入了 probe callable（例如实际调用 lceda-pro 查询对象数量/DRC 的函数），会一并执行。
"""

from __future__ import annotations

import json
from typing import Callable

from .runstore import RunStore, utc_now


class Watchdog:
    def __init__(self, store: RunStore, probe: Callable[[dict], dict] | None = None):
        self.store = store
        self.probe = probe

    def check(self, run_id: str | None = None) -> dict:
        rid = self.store.resolve(run_id)
        checks: list[dict] = []

        def add(name: str, ok: bool, detail: str) -> None:
            checks.append({"name": name, "ok": bool(ok), "detail": detail})

        # 1. 状态可读
        try:
            state = self.store.load_state(rid)
            add("state_readable", True, f"stage={state.get('stage')}, status={state.get('status')}")
        except Exception as exc:  # noqa: BLE001
            add("state_readable", False, str(exc))
            state = {}

        # 2. 工作区存在
        ws = state.get("workspace")
        ws_ok = bool(ws) and __import__("pathlib").Path(ws).is_dir()
        add("workspace_exists", ws_ok, str(ws) if ws else "未记录工作区")

        # 3. 检查点存在（阶段推进后必须有留档）
        ckpts = state.get("checkpoints") or []
        add("checkpoint_present", bool(ckpts), f"{len(ckpts)} 个检查点")

        # 4. 事件流可解析
        events_path = self.store.run_dir(rid) / "events.jsonl"
        bad_lines = 0
        total = 0
        if events_path.is_file():
            for line in events_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                total += 1
                try:
                    json.loads(line)
                except json.JSONDecodeError:
                    bad_lines += 1
            add("events_parseable", bad_lines == 0, f"{total} 条事件，{bad_lines} 条损坏")
        else:
            add("events_parseable", False, "events.jsonl 不存在")

        # 5. 可选探针（真实 EDA 状态）
        if self.probe is not None:
            try:
                res = self.probe(state)
                add("eda_probe", bool(res.get("ok", False)), json.dumps(res.get("detail", res), ensure_ascii=False)[:300])
            except Exception as exc:  # noqa: BLE001
                add("eda_probe", False, str(exc))

        result = {
            "run_id": rid,
            "ok": all(c["ok"] for c in checks),
            "checks": checks,
            "checked_at": utc_now(),
        }
        if not result["ok"]:
            failed = [c["name"] for c in checks if not c["ok"]]
            self.store.append_event(rid, kind="verify", message=f"看门狗报警：{', '.join(failed)}", ok=False)
        return result