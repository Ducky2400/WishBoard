"""检查点：里程碑快照、清单与一键回滚。"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .runstore import RunStore

_IGNORE = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".wishboard", "node_modules")


class CheckpointError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_manifest(root: Path) -> dict[str, dict]:
    """遍历目录生成 {相对路径: {size, sha256}} 清单。"""
    files: dict[str, dict] = {}
    if not root.is_dir():
        return files
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.parts:
            rel = p.relative_to(root).as_posix()
            files[rel] = {"size": p.stat().st_size, "sha256": _sha256(p)}
    return files


def _safe_label(label: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.\-\u4e00-\u9fff]+", "_", label.strip()) or "checkpoint"
    return s[:48]


class CheckpointManager:
    def __init__(self, store: RunStore):
        self.store = store

    def checkpoints_dir(self, run_id: str | None = None) -> Path:
        return self.store.run_dir(run_id) / "checkpoints"

    def create(self, run_id: str | None = None, label: str = "milestone", note: str = "") -> dict:
        rid = self.store.resolve(run_id)
        state = self.store.load_state(rid)
        workspace = Path(state["workspace"])
        if not workspace.is_dir():
            raise CheckpointError(f"工作区不存在：{workspace}")
        ck_dir = self.checkpoints_dir(rid)
        ck_dir.mkdir(parents=True, exist_ok=True)
        existing = sorted([d for d in ck_dir.iterdir() if (d / "manifest.json").is_file()])
        index = len(existing) + 1
        name = f"{index:03d}_{_safe_label(label)}"
        target = ck_dir / name
        if target.exists():
            shutil.rmtree(target)
        snap = target / "workspace"
        shutil.copytree(workspace, snap, ignore=_IGNORE)
        files = snapshot_manifest(snap)
        manifest = {
            "name": name,
            "index": index,
            "label": label,
            "note": note,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "workspace": str(workspace),
            "file_count": len(files),
            "total_size": sum(v["size"] for v in files.values()),
            "files": files,
        }
        (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        checkpoints = state.get("checkpoints", [])
        if not any(c.get("name") == name for c in checkpoints):
            checkpoints.append({
                "name": name,
                "index": index,
                "label": label,
                "note": note,
                "created_at": manifest["created_at"],
                "file_count": manifest["file_count"],
                "total_size": manifest["total_size"],
            })
        self.store.update_state(rid, checkpoints=checkpoints, latest_checkpoint=name)
        self.store.append_event(
            rid, kind="checkpoint",
            message=f"已打检查点 {name}（{len(files)} 个文件）",
            checkpoint=name, file_count=len(files),
        )
        return manifest

    def list(self, run_id: str | None = None) -> list[dict]:
        rid = self.store.resolve(run_id)
        ck_dir = self.checkpoints_dir(rid)
        out: list[dict] = []
        if ck_dir.is_dir():
            for d in sorted(ck_dir.iterdir()):
                mp = d / "manifest.json"
                if mp.is_file():
                    out.append(json.loads(mp.read_text(encoding="utf-8")))
        return out

    def load(self, run_id: str | None, checkpoint: str) -> dict:
        rid = self.store.resolve(run_id)
        ck_dir = self.checkpoints_dir(rid)
        # 支持完整名、序号（3 / 003）或名称前缀
        candidates = [d.name for d in ck_dir.iterdir() if (d / "manifest.json").is_file()] if ck_dir.is_dir() else []
        match = None
        if checkpoint in candidates:
            match = checkpoint
        else:
            for c in sorted(candidates):
                num = c.split("_", 1)[0]
                if checkpoint == num or checkpoint == num.lstrip("0") or c.startswith(checkpoint):
                    match = c
                    break
        if not match:
            raise CheckpointError(f"找不到检查点：{checkpoint}（可选：{', '.join(sorted(candidates)) or '无'}）")
        return json.loads((ck_dir / match / "manifest.json").read_text(encoding="utf-8"))

    def rollback(self, run_id: str | None = None, checkpoint: str | None = None) -> dict:
        rid = self.store.resolve(run_id)
        state = self.store.load_state(rid)
        if checkpoint is None:
            checkpoint = state.get("latest_checkpoint")
            if not checkpoint:
                raise CheckpointError("尚无检查点可回滚")
        manifest = self.load(rid, checkpoint)
        snap = self.checkpoints_dir(rid) / manifest["name"] / "workspace"
        if not snap.is_dir():
            raise CheckpointError(f"检查点快照缺失：{snap}")
        workspace = Path(state["workspace"])
        workspace.mkdir(parents=True, exist_ok=True)
        # 清理当前工作区（保留 .git），再拷贝快照
        for child in workspace.iterdir():
            if child.name == ".git":
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        for child in snap.iterdir():
            dest = workspace / child.name
            if child.is_dir():
                shutil.copytree(child, dest)
            else:
                shutil.copy2(child, dest)
        # 校验还原结果
        restored = snapshot_manifest(workspace)
        expected = manifest.get("files", {})
        mismatch = [k for k, v in expected.items() if restored.get(k, {}).get("sha256") != v.get("sha256")]
        if mismatch:
            raise CheckpointError(f"回滚校验失败，不一致文件：{mismatch[:5]}")
        self.store.append_event(
            rid, kind="rollback",
            message=f"已回滚到检查点 {manifest['name']}（{len(expected)} 个文件）",
            checkpoint=manifest["name"],
        )
        return {"checkpoint": manifest["name"], "restored_files": len(restored), "workspace": str(workspace)}