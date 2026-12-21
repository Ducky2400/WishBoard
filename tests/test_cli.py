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


def test_cli_doctor_reports_missing_lceda(tmp_path):
    home = tmp_path / ".wb"
    env = dict(os.environ)
    env["WISHBOARD_HOME"] = str(home)
    env.pop("LCEDA_PRO_BIN", None)
    p = subprocess.run([sys.executable, "-m", "wishboard", "doctor"], capture_output=True, text=True,
                       encoding="utf-8", cwd=str(ROOT), env=env, timeout=60)
    assert p.returncode == 0
    assert "WishBoard" in p.stdout