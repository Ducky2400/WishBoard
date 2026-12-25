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
import re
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

_VERSION_RE = re.compile(r"(\d+\.\d+\.\d+)(?:\.([0-9a-zA-Z]{6,}))?")
_EDITIONS = {
    "lceda-pro": ("mainland", "JLCEDA Pro"),
    "easyeda-pro": ("international", "EasyEDA Pro"),
}


def parse_help_version(text: str) -> tuple[str | None, str | None]:
    """从 `--help` 首行解析 (版本号, 构建号)，例如 `JLCEDA Pro 4.1.140.8cc86230`。"""
    for line in (text or "").splitlines()[:5]:
        m = _VERSION_RE.search(line)
        if m:
            return m.group(1), m.group(2)
    return None, None


def _registry_install_dirs() -> list[str]:
    """Windows：从卸载表读取 InstallLocation（读不到就返回空列表，不抛异常）。"""
    if sys.platform != "win32":
        return []
    try:
        import winreg  # type: ignore
    except Exception:  # noqa: BLE001
        return []
    found: list[str] = []
    roots = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, path in roots:
        try:
            with winreg.OpenKey(hive, path) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        name = winreg.EnumKey(root, i)
                        with winreg.OpenKey(root, name) as sub:
                            display = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                            if not any(tok in display for tok in ("嘉立创EDA", "LCEDA", "EasyEDA")):
                                continue
                            try:
                                loc = str(winreg.QueryValueEx(sub, "InstallLocation")[0]).strip()
                            except OSError:
                                loc = ""
                            if loc:
                                found.append(loc)
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def detect_lceda(*, probe: bool = True, timeout: float = 20.0,
                 search_paths: Sequence[str] | None = None) -> dict:
    """只读探测：返回安装位置、发行版、版本、是否在 PATH。不安装、不启动、不关闭编辑器。

    字段对齐官方 easyeda-cli-skill 的 detector：ok / distribution / edition / product /
    installDir / executable / command / onPath / version / buildId / cliCapable /
    ambiguous / selectedReason / installations / warnings。
    """
    warnings: list[str] = []
    cands: list[tuple[Path, str]] = []

    exe_env = os.environ.get("LCEDA_PRO_BIN")
    if exe_env and Path(exe_env).suffix.lower() != ".py":
        cands.append((Path(exe_env), "env:LCEDA_PRO_BIN"))
    for name in ("lceda-pro", "easyeda-pro", "lceda-pro.exe", "easyeda-pro.exe"):
        hit = shutil.which(name)
        if hit:
            cands.append((Path(hit), f"PATH:{name}"))
    for p in list(search_paths or []) + _WIN_DEFAULT_PATHS:
        if Path(p).is_file():
            cands.append((Path(p), "default-path"))
    for d in _registry_install_dirs():
        for name in ("lceda-pro.exe", "easyeda-pro.exe"):
            p = Path(d) / name
            if p.is_file():
                cands.append((p, "registry"))

    seen: set[str] = set()
    installations: list[dict] = []
    for path, source in cands:
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        command = path.stem.lower()
        edition, product = _EDITIONS.get(command, ("unknown", "unknown"))
        version = build = None
        version_file = path.parent / "version"
        if version_file.is_file():
            try:
                build = version_file.read_text(encoding="utf-8", errors="replace").strip()[:40] or None
            except OSError:
                build = None
        cli_capable = None
        if probe:
            try:
                proc = subprocess.run([str(path), "--help"], capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=timeout,
                                      stdin=subprocess.DEVNULL)
                version, build_from_help = parse_help_version(proc.stdout or "")
                build = build or build_from_help
                cli_capable = bool(version)
            except (OSError, subprocess.SubprocessError):
                cli_capable = False
        on_path = bool(shutil.which(command))
        installations.append({
            "distribution": command,
            "edition": edition,
            "product": product,
            "installDir": str(path.parent).replace("\\", "/"),
            "executable": str(path).replace("\\", "/"),
            "command": command,
            "onPath": on_path,
            "version": version,
            "buildId": build,
            "cliCapable": cli_capable,
            "source": source,
        })

    if not installations:
        return {"ok": False, "warnings": ["未找到桌面客户端（CLI 需 v4.1.70+）。不要自行下载安装，交给用户。"],
                "installations": []}

    prefer = sorted(installations, key=lambda i: (i["distribution"] != "lceda-pro", i["version"] or "0"))
    selected = prefer[0]
    ambiguous = len({i["distribution"] for i in installations}) > 1
    if ambiguous:
        warnings.append("同时装了两个发行版（lceda-pro / easyeda-pro），确认要驱动哪一个，不要混用会话")
    if not selected["onPath"]:
        warnings.append("可执行文件不在 PATH：用绝对路径调用")
    ver = selected.get("version")
    if ver:
        major = tuple(int(x) for x in ver.split("."))
        if major < (4, 1, 70):
            warnings.append(f"版本 {ver} 低于 CLI 门槛 4.1.70，需用户升级")
        elif major < (4, 1, 118):
            warnings.append(f"版本 {ver} 低于 4.1.118：没有 waitForAllDocsConsistent，需回退画布 API 并显式核对产物")
    return {
        "ok": True,
        "distribution": selected["distribution"],
        "edition": selected["edition"],
        "product": selected["product"],
        "installDir": selected["installDir"],
        "executable": selected["executable"],
        "command": selected["command"],
        "onPath": selected["onPath"],
        "version": selected["version"],
        "buildId": selected["buildId"],
        "cliCapable": selected["cliCapable"],
        "ambiguous": ambiguous,
        "selectedReason": f"{selected['source']}；按国内版优先、版本高者优先",
        "installations": installations,
        "warnings": warnings,
    }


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
        tmp_path: Path | None = None
        if code_file is None and code is not None and len(code.encode("utf-8")) > 24000:
            # Windows CreateProcess 命令行上限约 32K 字符；大段代码改走临时文件。
            import tempfile
            fd, name = tempfile.mkstemp(prefix="wishboard-invoke-", suffix=".js")
            os.close(fd)
            tmp_path = Path(name)
            tmp_path.write_text(code, encoding="utf-8")
            code_file = tmp_path
        try:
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
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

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