import json
import sys
from pathlib import Path

import pytest

from wishboard.lceda import Envelope, LcedaClient, LcedaError, _parse_json_output

FAKE_LCEDA = r'''
import json, sys
args = sys.argv[1:]
def out(obj):
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(0)
if args[:1] == ["--help"]:
    print("JLCEDA Pro 4.1.118.abcdef01")
    print("Usage: lceda-pro <command> [options]")
    sys.exit(0)
if args[:1] == ["doctor"]:
    out({"ok": True, "value": {"connected": True, "versionMatch": True, "endpoint": "X"}, "durationMs": 3})
if args[:2] == ["mode", "query"]:
    out({"ok": True, "value": {"mode": "HALF_OFFLINE"}})
if args[:1] == ["invoke"]:
    if "--code" in args and "boom" in args[args.index("--code") + 1]:
        out({"ok": False, "error": {"code": "EXECUTION_ERROR", "message": "boom"}})
    if "--code" in args and "notjson" in args[args.index("--code") + 1]:
        print("plain text garbage")
        sys.exit(0)
    out({"ok": True, "value": {"args": args}})
if args[:2] == ["session", "close"]:
    out({"ok": True, "value": {"args": args}})
if args[:1] == ["open"]:
    out({"ok": True, "value": {"sessionId": "sess-1", "args": args}})
out({"ok": True, "value": None})
'''


@pytest.fixture()
def fake_bin(tmp_path, monkeypatch):
    p = tmp_path / "fake_lceda.py"
    p.write_text(FAKE_LCEDA, encoding="utf-8")
    monkeypatch.setenv("LCEDA_PRO_BIN", str(p))
    return p


def test_resolve_uses_env_py_script(fake_bin):
    client = LcedaClient()
    assert client.resolve() == [sys.executable, str(fake_bin)]
    assert client.available() is True


def test_doctor_mode_version(fake_bin):
    c = LcedaClient()
    env = c.doctor()
    assert env.ok and env.value["connected"] is True
    assert c.mode_query().value["mode"] == "HALF_OFFLINE"
    assert "4.1.118" in (c.version() or "")


def test_invoke_passes_code_args_timeout(fake_bin):
    c = LcedaClient()
    env = c.invoke("sess-1", code="return 1", args={"a": 1}, timeout_ms=5000)
    assert env.ok
    argv = env.value["args"]
    assert argv[0] == "invoke" and argv[argv.index("--session") + 1] == "sess-1"
    assert argv[argv.index("--code") + 1] == "return 1"
    assert json.loads(argv[argv.index("--args") + 1]) == {"a": 1}
    assert argv[argv.index("--timeout") + 1] == "5000"


def test_invoke_business_failure_require_ok(fake_bin):
    c = LcedaClient()
    env = c.invoke("sess-1", code="boom()")
    assert env.ok is False  # CLI 执行成功但业务失败：ok 字段为 false
    assert env.error["code"] == "EXECUTION_ERROR"
    with pytest.raises(LcedaError):
        env.require_ok()


def test_invoke_non_json_raises(fake_bin):
    c = LcedaClient()
    with pytest.raises(LcedaError):
        c.invoke("sess-1", code="notjson")


def test_session_close_passes_destroy(fake_bin):
    c = LcedaClient()
    env = c.session_close("sess-1", destroy=True)
    argv = env.value["args"]
    assert argv[:2] == ["session", "close"]
    assert "--destroy" in argv


def test_open_headless_args(fake_bin):
    c = LcedaClient()
    env = c.open("D:/proj/board.eprj3", headless=True)
    argv = env.value["args"]
    assert argv[0] == "open"
    assert argv[argv.index("--headless") + 1] == "true"


def test_parse_json_tolerates_noise():
    assert _parse_json_output('log line\n{"ok": true, "value": 1}\n')["ok"] is True


def test_missing_executable_raises(monkeypatch, tmp_path):
    monkeypatch.delenv("LCEDA_PRO_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    c = LcedaClient(executable=None)
    # 若本机恰好装了默认路径则跳过该断言
    if c.resolve() is None:
        with pytest.raises(LcedaError):
            c.doctor()


def test_envelope_from_dict():
    env = Envelope.from_dict({"ok": True, "value": {"x": 1}, "durationMs": 2})
    assert env.ok and env.value == {"x": 1} and env.durationMs == 2