import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _cli(home: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["WISHBOARD_HOME"] = str(home)
    return subprocess.run(
        [sys.executable, "-m", "wishboard", *args],
        capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), env=env, timeout=60,
    )


def test_cli_full_local_flow(tmp_path):
    home = tmp_path / ".wb"
    p = _cli(home, "run", "start", "--title", "冒烟", "--wish", "做一块 ESP32-C3 温湿度计")
    assert p.returncode == 0, p.stderr
    assert "已创建运行" in p.stdout

    p = _cli(home, "narrate", "开始画原理图", "--stage", "schematic")
    assert p.returncode == 0, p.stderr

    p = _cli(home, "checkpoint", "create", "schematic_built", "--note", "首版")
    assert p.returncode == 0, p.stderr
    assert "001_schematic_built" in p.stdout

    p = _cli(home, "status")
    assert p.returncode == 0
    assert "schematic" in p.stdout and "001_schematic_built" in p.stdout

    p = _cli(home, "checkpoint", "list")
    assert "001_schematic_built" in p.stdout

    p = _cli(home, "qa", "report")
    assert p.returncode == 0, p.stderr
    assert "QA 报告" in p.stdout
    assert "下单就绪" in p.stdout
    assert "D3" in p.stdout and "缺证据" in p.stdout

    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps({
        "erc": {"errors": 0}, "drc": {"errors": 0},
        "netlist": {"sch_nets": 8, "pcb_nets": 8, "mismatches": 0},
        "bom": {"all_lcsc": True, "unavailable": [], "alternatives": True, "cost_cny": 30},
    }), encoding="utf-8")
    p = _cli(home, "qa", "record", str(evidence))
    assert p.returncode == 0, p.stderr
    assert "verify_record" in p.stdout or "updated_at" in p.stdout
    p = _cli(home, "qa", "report")
    assert p.returncode == 0, p.stderr
    assert "ERC 0 错" in p.stdout and "网表 8↔8 一致" in p.stdout

    p = _cli(home, "qa", "record", str(tmp_path / "missing.json"))
    assert p.returncode == 1

    p = _cli(home, "grade", "A")
    assert p.returncode == 0

    p = _cli(home, "pause")
    assert "已暂停" in p.stdout
    p = _cli(home, "pause", "--resume")
    assert "已继续" in p.stdout

    p = _cli(home, "kb", "list")
    assert p.returncode == 0 and "usb_c_5v_input" in p.stdout

    p = _cli(home, "case", "validate", "--dir", "cases", "--replay")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "FAIL" not in p.stdout


def test_cli_spec_flow(tmp_path):
    home = tmp_path / ".wb"
    spec = tmp_path / "spec.json"
    p = _cli(home, "spec", "init", "做一块温湿度计", "-o", str(spec))
    assert p.returncode == 0
    p = _cli(home, "spec", "card", str(spec))
    assert p.returncode == 0 and "供电方式" in p.stdout
    p = _cli(home, "spec", "answer", str(spec), json.dumps({"mechanical.size_max_mm": "40x30"}, ensure_ascii=False))
    assert p.returncode == 0
    p = _cli(home, "spec", "defaults", str(spec))
    assert p.returncode == 0 and "可生成：True" in p.stdout
    p = _cli(home, "spec", "check", str(spec))
    assert p.returncode == 0, p.stdout
    data = json.loads(p.stdout)
    assert data["ready_to_generate"] is True


def test_cli_build_ir_validation_and_conflict(tmp_path):
    home = tmp_path / ".wb"
    p = _cli(home, "run", "start", "--title", "IR 参数校验", "--wish", "测试外部 IR 入口")
    assert p.returncode == 0, p.stderr

    bad_ir = tmp_path / "bad_ir.json"
    bad_ir.write_text(json.dumps({"version": 1, "id": "bad", "components": [], "nets": {}, "schematic": {}}), encoding="utf-8")
    p = _cli(home, "lceda", "build", "--ir", str(bad_ir))
    assert p.returncode == 1
    assert "电路 IR 校验失败" in p.stderr
    assert "尚未打开 lceda-pro 会话" not in p.stderr

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{oops", encoding="utf-8")
    p = _cli(home, "lceda", "build", "--ir", str(bad_json))
    assert p.returncode == 1
    assert "不是合法 JSON" in p.stderr

    p = _cli(home, "lceda", "build", "--ir", str(bad_ir), "--circuit", "minimal_blinky")
    assert p.returncode == 1
    assert "只能二选一" in p.stderr


def test_cli_doctor_reports_missing_lceda(tmp_path):
    home = tmp_path / ".wb"
    env = dict(os.environ)
    env["WISHBOARD_HOME"] = str(home)
    env.pop("LCEDA_PRO_BIN", None)
    p = subprocess.run([sys.executable, "-m", "wishboard", "doctor"], capture_output=True, text=True,
                       encoding="utf-8", cwd=str(ROOT), env=env, timeout=60)
    assert p.returncode == 0
    assert "WishBoard" in p.stdout


def test_cli_lceda_driver_commands_without_session(tmp_path):
    home = tmp_path / ".wb"
    p = _cli(home, "lceda", "autoroute", "--help")
    assert p.returncode == 0 and "--widths" in p.stdout and "--mode" in p.stdout
    p = _cli(home, "lceda", "build", "--help")
    assert p.returncode == 0 and "minimal_blinky" in p.stdout
    p = _cli(home, "run", "start", "--title", "无会话", "--wish", "测试")
    assert p.returncode == 0, p.stderr
    for cmd in ("build", "tree", "evidence", "export", "autoroute", "measure"):
        p = _cli(home, "lceda", cmd)
        assert p.returncode == 1, f"{cmd} 应报错"
        assert "lceda init" in p.stderr
    p = _cli(home, "lceda", "close")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["closed"] is False


def test_cli_rollback_closes_tracked_session_first(tmp_path):
    fake = tmp_path / "fake_lceda.py"
    fake.write_text(
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "if args[:2] == ['session', 'close']:\n"
        "    sid = args[args.index('--session') + 1]\n"
        "    print(json.dumps({'ok': True, 'value': {'sessionId': sid, 'destroyed': '--destroy' in args}}))\n"
        "else:\n"
        "    print(json.dumps({'ok': True, 'value': None}))\n",
        encoding="utf-8",
    )
    home = tmp_path / ".wb"
    env = dict(os.environ)
    env["WISHBOARD_HOME"] = str(home)
    env["LCEDA_PRO_BIN"] = str(fake)

    def run(*args):
        return subprocess.run([sys.executable, "-m", "wishboard", *args], capture_output=True, text=True,
                              encoding="utf-8", cwd=str(ROOT), env=env, timeout=60)

    assert run("run", "start", "--title", "回滚", "--wish", "测试").returncode == 0
    assert run("checkpoint", "create", "schematic_built").returncode == 0
    rid = (home / "current_run").read_text(encoding="utf-8").strip()
    state_file = home / "runs" / rid / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["session_id"] = "sess-owned"
    state_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    p = run("rollback", "--to", "001")
    assert p.returncode == 0, p.stderr
    assert "已先关闭本次运行的 lceda-pro 会话" in p.stdout
    after = json.loads(state_file.read_text(encoding="utf-8"))
    assert after["session_id"] is None