import json
from pathlib import Path

from wishboard.checkpoint import CheckpointManager
from wishboard.qa import QAService
from wishboard.runstore import RunStore
from wishboard.spec import A_FIELDS, apply_answers, completeness, new_spec, save_spec
from wishboard.watchdog import Watchdog

ROOT = Path(__file__).resolve().parents[1]


def _full_spec():
    spec = new_spec("做一块测试板")
    answers = {}
    for f in A_FIELDS:
        answers[f["field"]] = "40x30" if f["type"] == "text" else next(o["value"] for o in f["options"] if o.get("recommended"))
    apply_answers(spec, answers)
    return spec


def _evidence_ok():
    """与默认 spec（USB-C 5V / ESP32-C3 / SHT3x / 2xM2.5 / 40x30 / 20-50 元）对应的合格证据。"""
    return {
        "erc": {"errors": 0, "warnings": 0, "source": "pytest"},
        "drc": {"errors": 0, "warnings": 0, "source": "pytest"},
        "netlist": {"sch_nets": 24, "pcb_nets": 24, "mismatches": 0},
        "board": {
            "usb_cc_pulldown_5k1": True,
            "lipo_charger_present": False,
            "i2c_pullups_present": True,
            "i2c_address_conflict": False,
            "connectors_on_edge": True,
            "mounting_holes": 2,
            "antenna_keepout": True,
            "decoupling_near_pins": True,
            "trace_widths_ok": True,
            "outline_mm": [38, 28],
        },
        "bom": {"all_lcsc": True, "unavailable": [], "alternatives": True, "cost_cny": 42.5, "budget_cny": 50},
    }


def _prepare_run(store, run_with_ws):
    rid = run_with_ws["id"]
    run_dir = store.run_dir(rid)
    ws = Path(run_with_ws["workspace"])
    (ws / "board.eprj3").write_text("x", encoding="utf-8")
    CheckpointManager(store).create(label="init")
    save_spec(_full_spec(), run_dir / "spec.json")
    store.update_state(rid, spec_file="spec.json", grade="A")
    (run_dir / "artifacts" / "gerber.zip").write_bytes(b"PK\x03\x04fake")
    return rid, run_dir


def test_watchdog_alerts_without_checkpoint(store, run_with_ws):
    res = Watchdog(store).check()
    assert res["ok"] is False
    assert any(c["name"] == "checkpoint_present" and not c["ok"] for c in res["checks"])
    assert any(e["kind"] == "verify" and e.get("ok") is False for e in store.read_events())


def test_watchdog_passes_after_checkpoint(store, run_with_ws):
    ws = Path(run_with_ws["workspace"])
    (ws / "hello.txt").write_text("hi", encoding="utf-8")
    CheckpointManager(store).create(label="init")
    res = Watchdog(store).check()
    assert res["ok"] is True


def test_watchdog_with_probe(store, run_with_ws):
    CheckpointManager(store).create(label="init")
    res = Watchdog(store, probe=lambda st: {"ok": True, "detail": {"drc": 0}}).check()
    assert res["ok"] is True
    assert any(c["name"] == "eda_probe" and c["ok"] for c in res["checks"])


def test_qa_report_flow(store, run_with_ws):
    rid, run_dir = _prepare_run(store, run_with_ws)
    svc = QAService(store)
    svc.record(_evidence_ok(), rid)

    report = svc.report(rid)
    statuses = {c["id"]: c["status"] for c in report["checks"]}
    assert statuses["Q1"] == "pass"
    assert statuses["Q2"] == "pass"
    assert statuses["Q3"] == "pass"
    assert statuses["Q5"] == "pass"
    assert statuses["Q6"] == "pass"
    assert statuses["D1"] == "pass"
    assert statuses["D2"] == "pass"
    assert statuses["D3"] == "pass"
    assert statuses["D4"] == "pass"
    # 未留档实板点亮 → D5 warn；下单就绪仍为真
    assert statuses["D5"] == "warn"
    assert report["overall"] == "warn"
    assert report["order_ready"] is True
    assert report["verification"]["present"] is True
    assert "board" in report["verification"]["sections"]
    assert (run_dir / "report.md").is_file()
    assert "QA 报告" in report["markdown"]
    assert "下单就绪：**是**" in report["markdown"]
    assert (run_dir / "verification.json").is_file()


def test_qa_d_checks_without_evidence_are_warn(store, run_with_ws):
    rid, _ = _prepare_run(store, run_with_ws)
    report = QAService(store).report(rid)
    statuses = {c["id"]: c["status"] for c in report["checks"]}
    for cid in ("D1", "D2", "D3", "D4", "D5"):
        assert statuses[cid] == "warn", cid
    assert report["overall"] == "warn"
    assert report["order_ready"] is False
    assert report["verification"]["present"] is False


def test_qa_d_checks_fail_on_bad_evidence(store, run_with_ws):
    rid, _ = _prepare_run(store, run_with_ws)
    svc = QAService(store)
    bad = _evidence_ok()
    bad["erc"]["errors"] = 2
    bad["drc"]["errors"] = 1
    bad["netlist"]["mismatches"] = 3
    bad["board"]["usb_cc_pulldown_5k1"] = False
    bad["board"]["mounting_holes"] = 0
    bad["board"]["outline_mm"] = [50, 30]
    bad["bom"]["unavailable"] = ["U9"]
    bad["bom"]["cost_cny"] = 88.0
    bad["bom"]["alternatives"] = False
    svc.record(bad, rid)

    report = svc.report(rid)
    by_id = {c["id"]: c for c in report["checks"]}
    for cid in ("D1", "D2", "D3", "D4"):
        assert by_id[cid]["status"] == "fail", cid
    assert "ERC 错误 2 个" in by_id["D3"]["detail"]
    assert "网表不符 3 处" in by_id["D3"]["detail"]
    assert "CC 5.1k" in by_id["D1"]["detail"]
    assert "安装孔" in by_id["D2"]["detail"]
    assert "外形不超 40x30mm" in by_id["D2"]["detail"]
    assert "超出预算" in by_id["D4"]["detail"]
    assert "缺货" in by_id["D4"]["detail"]
    assert report["order_ready"] is False
    assert report["overall"] == "fail"


def test_qa_d5_bringup_and_order_ready(store, run_with_ws):
    rid, _ = _prepare_run(store, run_with_ws)
    svc = QAService(store)
    ev = _evidence_ok()
    ev["bringup"] = {"lit": True, "note": "首板上电，串口与传感器正常"}
    svc.record(ev, rid)
    report = svc.report(rid)
    by_id = {c["id"]: c for c in report["checks"]}
    assert by_id["D5"]["status"] == "pass"
    assert report["overall"] == "pass"
    assert report["order_ready"] is True

    svc.record({"bringup": {"lit": False, "note": "上电无反应"}}, rid)
    report = svc.report(rid)
    assert {c["id"]: c["status"] for c in report["checks"]}["D5"] == "fail"
    assert report["order_ready"] is False


def test_qa_record_deep_merge_and_budget_fallback(store, run_with_ws):
    rid, run_dir = _prepare_run(store, run_with_ws)
    svc = QAService(store)
    svc.record({"erc": {"errors": 0}}, rid)
    svc.record({"drc": {"errors": 0}, "netlist": {"sch_nets": 10, "pcb_nets": 10, "mismatches": 0}}, rid)
    svc.record({"board": {"usb_cc_pulldown_5k1": True}}, rid)
    res = svc.record({"board": {"mounting_holes": 2, "usb_cc_pulldown_5k1": False}}, rid)
    assert set(res["sections"]) >= {"erc", "drc", "netlist", "board"}
    data = json.loads((run_dir / "verification.json").read_text(encoding="utf-8"))
    assert data["erc"]["errors"] == 0 and data["drc"]["errors"] == 0
    assert data["netlist"]["pcb_nets"] == 10
    assert data["board"]["mounting_holes"] == 2
    # 同段深合并：False 覆盖 True，而其它字段保留
    assert data["board"]["usb_cc_pulldown_5k1"] is False
    assert any(e["kind"] == "verify_record" for e in store.read_events(rid))

    # 预算缺省时回落到 spec 档位（20_50 → 50 元）
    svc.record({"bom": {"all_lcsc": True, "unavailable": [], "alternatives": True, "cost_cny": 60}}, rid)
    report = svc.report(rid)
    d4 = {c["id"]: c for c in report["checks"]}["D4"]
    assert d4["status"] == "fail" and "超出预算 50.0 元" in d4["detail"]


def test_example_evidence_matches_default_spec(store, run_with_ws):
    rid, _ = _prepare_run(store, run_with_ws)
    svc = QAService(store)
    example = json.loads((ROOT / "kb" / "verification.example.json").read_text(encoding="utf-8"))
    svc.record(example, rid)
    report = svc.report(rid)
    statuses = {c["id"]: c["status"] for c in report["checks"]}
    for cid in ("D1", "D2", "D3", "D4"):
        assert statuses[cid] == "pass", cid
    assert report["order_ready"] is True
    # 以下划线开头的注释字段不计入证据段
    assert all(not s.startswith("_") for s in report["verification"]["sections"])


def test_qa_diff_and_export(store, run_with_ws, tmp_path):
    rid = run_with_ws["id"]
    run_dir = store.run_dir(rid)
    ws = Path(run_with_ws["workspace"])
    mgr = CheckpointManager(store)
    (ws / "a.txt").write_text("1", encoding="utf-8")
    mgr.create(label="first")
    (ws / "a.txt").write_text("2", encoding="utf-8")
    (ws / "b.txt").write_text("new", encoding="utf-8")
    mgr.create(label="second")

    svc = QAService(store)
    d = svc.diff(rid, "001", "002")
    assert d["changed"] == ["a.txt"]
    assert d["added"] == ["b.txt"]
    assert d["removed"] == []
    assert d["identical"] is False

    (run_dir / "artifacts" / "BOM.csv").write_text("x,y\n", encoding="utf-8")
    svc.record(_evidence_ok(), rid)
    out = tmp_path / "export_out"
    res = svc.export(rid, out_dir=out)
    assert Path(res["zip"]).is_file()
    assert (out / "REPORT.md").is_file()
    assert (out / "BOM.csv").is_file()
    assert (out / "verification.json").is_file()
    assert "BOM.csv" in res["files"]
    assert "verification.json" in res["files"]


def test_run_store_current_and_resolve(store):
    s1 = store.new_run(title="a")
    assert store.current_run_id() == s1["id"]
    assert store.resolve(None) == s1["id"]
    s2 = store.new_run(title="b")
    assert store.current_run_id() == s2["id"]
    assert len(store.list_runs()) == 2