"""嘉立创 EDA 专业版 CLI（lceda-pro）驱动封装。

官方文档：https://prodocs.lceda.cn/cn/api/guide/cli.html

设计约定：
- 所有命令返回统一的 JSON 信封 {ok, value, logs, durationMs}（失败时为 {ok:false, error:{code,message}}）。
- Windows 下 PowerShell 无法直接捕获 lceda-pro 的标准输出，本模块用 subprocess 管道读取，
  与 PowerShell 管道无关。
- 不硬编码 API 签名：需要查询时通过 doc_api / doc_format 实时向客户端询问。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence


class LcedaError(RuntimeError):
    """CLI 无法执行、返回非 JSON 或业务返回 ok=false 时抛出。"""

    def __init__(self, message: str, envelope: "Envelope | None" = None,
                 returncode: int | None = None, stderr: str = "", stdout: str = ""):
        super().__init__(message)
        self.envelope = envelope
        self.returncode = returncode
        self.stderr = stderr
        self.stdout = stdout


@dataclass
class Envelope:
    ok: bool
    value: Any = None
    error: dict | None = None
    logs: list = field(default_factory=list)
    durationMs: int | None = None
    raw: dict = field(default_factory=dict)

    def require_ok(self) -> "Envelope":
        if not self.ok:
            msg = ""
            if isinstance(self.error, dict):
                msg = f"{self.error.get('code', 'ERROR')}: {self.error.get('message', '')}"
            raise LcedaError(f"lceda-pro 业务返回失败 — {msg}", envelope=self)
        return self

    @classmethod
    def from_dict(cls, data: dict) -> "Envelope":
        return cls(
            ok=bool(data.get("ok", False)),
            value=data.get("value"),
            error=data.get("error"),
            logs=data.get("logs") or [],
            durationMs=data.get("durationMs"),
            raw=data,
        )


def _parse_json_output(text: str) -> dict:
    """从 CLI stdout 中提取 JSON 信封（容忍前后空白与杂散日志）。"""
    text = text.strip()
    if not text:
        raise ValueError("empty output")
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    # 容错：截取第一个 '{' 到最后一个 '}'
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        data = json.loads(text[start:end + 1])
        if isinstance(data, dict):
            return data
    raise ValueError("output is not a JSON object")


_WIN_DEFAULT_PATHS = [
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"C:\Program Files\easyeda-pro\easyeda-pro.exe",
    r"C:\Program Files (x86)\lceda-pro\lceda-pro.exe",
]


class LcedaClient:
    """对 lceda-pro CLI 的薄封装。"""

    def __init__(self, executable: Sequence[str] | str | None = None, default_timeout: float = 180.0):
        self._explicit = executable
        self.default_timeout = default_timeout

    # ------------------------------------------------------------------ 探测
    def resolve(self) -> list[str] | None:
        """返回可执行命令前缀；找不到返回 None。

        支持：
        - 显式传入（字符串或序列）
        - 环境变量 LCEDA_PRO_BIN（若为 .py 脚本则以当前 Python 解释器执行，便于测试）
        - PATH 中的 lceda-pro / easyeda-pro
        - Windows 默认安装路径
        """
        exe: Sequence[str] | str | None = self._explicit or os.environ.get("LCEDA_PRO_BIN")
        if exe:
            if isinstance(exe, str):
                p = Path(exe)
                if p.suffix.lower() == ".py":
                    return [sys.executable, str(p)]
                return [exe]
            return list(exe)
        for name in ("lceda-pro", "lceda-pro.exe", "easyeda-pro", "easyeda-pro.exe"):
            found = shutil.which(name)
            if found:
                return [found]
        for candidate in _WIN_DEFAULT_PATHS:
            if Path(candidate).is_file():
                return [candidate]
        return None

    def available(self) -> bool:
        return self.resolve() is not None

    # ------------------------------------------------------------------ 底层执行
    def run_raw(self, args: Sequence[str], timeout: float | None = None) -> subprocess.CompletedProcess:
        cmd = self.resolve()
        if not cmd:
            raise LcedaError(
                "未找到 lceda-pro 可执行文件：请安装嘉立创 EDA 专业版 v4.1.118+，或设置环境变量 LCEDA_PRO_BIN"
            )
        full = [*cmd, *[str(a) for a in args]]
        try:
            proc = subprocess.run(
                full,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or self.default_timeout,
                stdin=subprocess.DEVNULL,
            )
        except FileNotFoundError as exc:
            raise LcedaError(f"无法启动 {full[0]}: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise LcedaError(f"命令超时（{timeout or self.default_timeout}s）: {' '.join(full)}") from exc
        return proc

    def run(self, args: Sequence[str], timeout: float | None = None) -> Envelope:
        proc = self.run_raw(args, timeout=timeout)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        try:
            data = _parse_json_output(out)
        except Exception as exc:  # noqa: BLE001
            raise LcedaError(
                f"lceda-pro 输出不是合法 JSON（exit={proc.returncode}）: {exc}",
                returncode=proc.returncode,
                stderr=err,
                stdout=out,
            ) from exc
        env = Envelope.from_dict(data)
        if proc.returncode != 0 and env.ok:
            env.ok = False
            env.error = env.error or {"code": "NON_ZERO_EXIT", "message": err or f"exit {proc.returncode}"}
        return env

    # ------------------------------------------------------------------ 常用命令
    def doctor(self) -> Envelope:
        return self.run(["doctor"])

    def mode_query(self) -> Envelope:
        return self.run(["mode", "query"])

    def version(self) -> str | None:
        """从 `--help` 头部读取客户端版本（例如 'JLCEDA Pro 4.1.123'）。"""
        try:
            proc = self.run_raw(["--help"], timeout=20)
        except LcedaError:
            return None
        first = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()
        for line in first[:3]:
            if "Pro" in line or "EDA" in line:
                return line.strip()
        return None

    def open(self, path: str | os.PathLike | None = None, headless: bool = False) -> Envelope:
        args: list[str] = ["open"]
        if path is not None:
            args += ["--path", str(Path(path).as_posix())]
        if headless:
            args += ["--headless", "true"]
        return self.run(args, timeout=max(self.default_timeout, 120))

    def session_list(self) -> Envelope:
        return self.run(["session", "list"])

    def session_close(self, session_id: str, destroy: bool = True) -> Envelope:
        args = ["session", "close", "--session", session_id]
        if destroy:
            args.append("--destroy")
        return self.run(args)

    def invoke(
        self,
        session: str,
        code: str | None = None,
        code_file: str | os.PathLike | None = None,
        args: dict | None = None,
        timeout_ms: int | None = None,
    ) -> Envelope:
        """在指定会话内执行 JS。注意：ok=true 只代表 JS 执行完毕，业务结果需检查 value。"""
        if not code and not code_file:
            raise ValueError("invoke 需要 code 或 code_file")
        cmd: list[str] = ["invoke", "--session", str(session)]
        if code_file is not None:
            cmd += ["--code-file", str(Path(code_file).as_posix())]
        elif code is not None:
            cmd += ["--code", code]
        if args is not None:
            if not isinstance(args, dict):
                raise TypeError("args 必须是 JSON 对象（dict）")
            cmd += ["--args", json.dumps(args, ensure_ascii=False)]
        eff_timeout_ms = timeout_ms or int(self.default_timeout * 1000)
        cmd += ["--timeout", str(eff_timeout_ms)]
        return self.run(cmd, timeout=max(eff_timeout_ms / 1000.0 + 15.0, self.default_timeout))

    def doc_api(self, class_name: str | None = None, method_name: str | None = None) -> Envelope:
        args = ["doc", "api"]
        if class_name:
            args += ["--class-name", class_name]
        if method_name:
            args += ["--method-name", method_name]
        return self.run(args)

    def doc_format(self, class_name: str | None = None) -> Envelope:
        args = ["doc", "format"]
        if class_name:
            args += ["--class-name", class_name]
        return self.run(args)

    def format_validate(self, file: str | os.PathLike) -> Envelope:
        return self.run(["format", "validate", "--file", str(Path(file).as_posix())])