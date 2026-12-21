"""运行环境与路径约定。"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "wishboard"


def home_dir(start: Path | None = None) -> Path:
    """返回 WishBoard 运行状态根目录。

    优先级：环境变量 WISHBOARD_HOME > 当前目录下的 .wishboard/
    """
    env = os.environ.get("WISHBOARD_HOME")
    if env:
        return Path(env).expanduser().resolve()
    base = (start or Path.cwd()).resolve()
    return (base / ".wishboard").resolve()


def repo_root(start: Path | None = None) -> Path:
    """从 start（默认当前目录）向上查找包含 kb/registry.json 的仓库根目录。"""
    cur = (start or Path.cwd()).resolve()
    for p in [cur, *cur.parents]:
        if (p / "kb" / "registry.json").is_file():
            return p
    return Path(__file__).resolve().parent.parent