"""知识库加载：功能积木 / 布局积木（参考工法，拓展方向）与质量规则。"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .config import repo_root


def kb_dir() -> Path:
    env = os.environ.get("WISHBOARD_KB")
    if env:
        return Path(env).expanduser().resolve()
    return repo_root() / "kb"


def load_registry() -> dict:
    p = kb_dir() / "registry.json"
    if not p.is_file():
        return {"version": 0, "blocks": []}
    return json.loads(p.read_text(encoding="utf-8"))


def load_rules() -> dict:
    p = kb_dir() / "rules.json"
    if not p.is_file():
        return {"version": 0, "rules": []}
    return json.loads(p.read_text(encoding="utf-8"))


def list_blocks(kind: str | None = None) -> list[dict]:
    blocks = load_registry().get("blocks", [])
    if kind:
        blocks = [b for b in blocks if b.get("kind") == kind]
    return blocks


def get_block(block_id: str) -> dict | None:
    for b in list_blocks():
        if b.get("id") == block_id:
            return b
    return None