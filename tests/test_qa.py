import json
from pathlib import Path

from wishboard.checkpoint import CheckpointManager
from wishboard.qa import QAService
from wishboard.runstore import RunStore
from wishboard.spec import A_FIELDS, apply_answers, completeness, new_spec, save_spec
from wishboard.watchdog import Watchdog


def _full_spec():
    spec = new_spec("做一块测试板")
    answers = {}
    for f in A_FIELDS:
        answers[f["field"]] = "40x30" if f["type"] == "text" else next(o["value"] for o in f["options"] if o.get("recommended"))
    apply_answers(spec, answers)
    return spec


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
    rid = run_with_ws["id"]
    run_dir = store.run_dir(rid)
    ws = Path(run_with_ws["workspace"])
    (ws / "board.eprj3").write_text("x", encoding="utf-8")
    CheckpointManager(store).create(label="init")
    save_spec(_full_spec(), run_dir / "spec.json")
    store.update_state(rid, spec_file="spec.json", grade="A")
    (run_dir / "artifacts" / "gerber.zip").write_bytes(b"PK\x03\x04fake")

    svc = QAService(store)
    report = svc.report(rid)
    statuses = {c["id"]: c["status"] for c in report["checks"]}
    assert statuses["Q1"] == "pass"
    assert statuses["Q2"] == "pass"
    assert statuses["Q3"] == "pass"
    assert statuses["Q5"] == "pass"
    assert statuses["Q6"] == "pass"
    assert report["overall"] == "pass"
    assert (run_dir / "report.md").is_file()
    assert "QA 报告" in report["markdown"]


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
    out = tmp_path / "export_out"
    res = svc.export(rid, out_dir=out)
    assert Path(res["zip"]).is_file()
    assert (out / "REPORT.md").is_file()
    assert (out / "BOM.csv").is_file()
    assert "BOM.csv" in res["files"]


def test_run_store_current_and_resolve(store):
    s1 = store.new_run(title="a")
    assert store.current_run_id() == s1["id"]
    assert store.resolve(None) == s1["id"]
    s2 = store.new_run(title="b")
    assert store.current_run_id() == s2["id"]
    assert len(store.list_runs()) == 2