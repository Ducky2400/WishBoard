import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_mcp(home: Path, messages: list[dict]) -> dict[int, dict]:
    payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n"
    env = dict(os.environ)
    env["WISHBOARD_HOME"] = str(home)
    proc = subprocess.run(
        [sys.executable, "-m", "wishboard", "--mcp", "stdio"],
        input=payload, capture_output=True, text=True, encoding="utf-8",
        cwd=str(ROOT), env=env, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    out: dict[int, dict] = {}
    for line in proc.stdout.splitlines():
        if line.strip():
            msg = json.loads(line)
            out[msg.get("id")] = msg
    return out


def test_mcp_initialize_list_and_tools(tmp_path):
    home = tmp_path / ".wb"
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "drive.start", "arguments": {"title": "演示", "wish": "做一块温湿度计"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "drive.narrate", "arguments": {"message": "正在放置 U1", "stage": "schematic"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "drive.checkpoint", "arguments": {"label": "schematic_built"}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "qa.verify", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "kb.blocks", "arguments": {"kind": "functional"}}},
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "no.such.tool", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 9, "method": "ping"},
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "qa.record", "arguments": {"evidence": {
            "erc": {"errors": 0}, "drc": {"errors": 0},
            "netlist": {"sch_nets": 5, "pcb_nets": 5, "mismatches": 0},
        }}}},
        {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "qa.verify", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "lceda.close", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "lceda.tree", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": {"name": "lceda.build", "arguments": {"ir": {"version": 1, "id": "bad"}}}},
        {"jsonrpc": "2.0", "id": 15, "method": "tools/call", "params": {"name": "lceda.build", "arguments": {"circuit": "minimal_blinky", "ir": {"version": 1}}}},
    ]
    res = _run_mcp(home, msgs)
    # initialize
    assert res[1]["result"]["serverInfo"]["name"] == "wishboard"
    # tools/list
    names = [t["name"] for t in res[2]["result"]["tools"]]
    for expect in ["drive.start", "drive.checkpoint", "drive.rollback", "drive.narrate", "drive.status",
                   "drive.pause", "drive.set_grade", "lceda.init", "lceda.build", "lceda.tree", "lceda.evidence",
                   "lceda.export", "lceda.autoroute", "lceda.close", "qa.verify", "qa.record", "qa.diff", "qa.export",
                   "kb.blocks", "kb.rules", "spec.card"]:
        assert expect in names
    assert len(names) == 21
    assert len(set(names)) == 21
    # drive.start
    started = json.loads(res[3]["result"]["content"][0]["text"])
    assert started["id"] and started["wish"] == "做一块温湿度计"
    # narrate
    ev = json.loads(res[4]["result"]["content"][0]["text"])
    assert ev["message"] == "正在放置 U1" and ev["stage"] == "schematic"
    # checkpoint
    ck = json.loads(res[5]["result"]["content"][0]["text"])
    assert ck["name"] == "001_schematic_built"
    # qa.verify
    verify = json.loads(res[6]["result"]["content"][0]["text"])
    assert verify["watchdog"]["ok"] is True
    assert "overall" in verify["report"]
    # kb.blocks
    blocks = json.loads(res[7]["result"]["content"][0]["text"])["blocks"]
    assert blocks and all(b["kind"] == "functional" for b in blocks)
    # unknown tool → isError
    assert res[8]["result"]["isError"] is True
    assert res[9]["result"] == {}
    # qa.record
    rec = json.loads(res[10]["result"]["content"][0]["text"])
    assert rec["sections"] == ["drc", "erc", "netlist"]
    # qa.verify：D3 依据记录的证据判定为 pass
    verify2 = json.loads(res[11]["result"]["content"][0]["text"])
    d3 = {c["id"]: c for c in verify2["report"]["checks"]}["D3"]
    assert d3["status"] == "pass" and "网表 5↔5 一致" in d3["detail"]
    # lceda.close：没有打开会话时安全返回 closed=False
    closed = json.loads(res[12]["result"]["content"][0]["text"])
    assert closed["closed"] is False
    build_tool = next(t for t in res[2]["result"]["tools"] if t["name"] == "lceda.build")
    assert {"circuit", "ir", "board", "checkpoint"} <= set(build_tool["inputSchema"]["properties"])
    assert "ir" in build_tool["description"]
    # lceda.tree：没有会话时报错而不是假装成功
    assert res[13]["result"]["isError"] is True
    assert "lceda.init" in res[13]["result"]["content"][0]["text"]
    # lceda.build 外部 IR：先校验 IR，错误信息直指校验失败而不是先要求初始化会话
    assert res[14]["result"]["isError"] is True
    assert "电路 IR 校验失败" in res[14]["result"]["content"][0]["text"]
    assert res[15]["result"]["isError"] is True
    assert "只能二选一" in res[15]["result"]["content"][0]["text"]


def test_mcp_without_run_returns_error(tmp_path):
    res = _run_mcp(tmp_path / ".wb", [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "drive.status", "arguments": {}}},
    ])
    assert res[1]["result"]["isError"] is True