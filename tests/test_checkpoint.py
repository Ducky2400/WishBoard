import pytest

from wishboard.checkpoint import CheckpointError, CheckpointManager


def test_checkpoint_and_rollback_roundtrip(store, run_with_ws):
    ws = run_with_ws["workspace"]
    mgr = CheckpointManager(store)

    (ws := __import__("pathlib").Path(ws))
    (ws / "board.eprj3").write_text("v1", encoding="utf-8")
    (ws / "sub").mkdir()
    (ws / "sub" / "a.txt").write_text("A", encoding="utf-8")

    m1 = mgr.create(label="schematic_built", note="第一版原理图")
    assert m1["name"] == "001_schematic_built"
    assert m1["file_count"] == 2

    # 修改与新增
    (ws / "board.eprj3").write_text("v2-broken", encoding="utf-8")
    (ws / "extra.txt").write_text("junk", encoding="utf-8")
    mgr.create(label="routed")
    assert [c["name"] for c in mgr.list()] == ["001_schematic_built", "002_routed"]

    # 回滚到第一个检查点
    res = mgr.rollback(checkpoint="001")
    assert res["checkpoint"] == "001_schematic_built"
    assert (ws / "board.eprj3").read_text(encoding="utf-8") == "v1"
    assert (ws / "sub" / "a.txt").read_text(encoding="utf-8") == "A"
    assert not (ws / "extra.txt").exists()

    state = store.load_state()
    assert state["latest_checkpoint"] == "002_routed"
    events = store.read_events()
    assert any(e["kind"] == "rollback" for e in events)


def test_rollback_defaults_to_latest(store, run_with_ws):
    ws = __import__("pathlib").Path(run_with_ws["workspace"])
    mgr = CheckpointManager(store)
    (ws / "f.txt").write_text("one", encoding="utf-8")
    mgr.create(label="one")
    (ws / "f.txt").write_text("two", encoding="utf-8")
    mgr.create(label="two")
    (ws / "f.txt").write_text("three", encoding="utf-8")
    res = mgr.rollback()
    assert res["checkpoint"] == "002_two"
    assert (ws / "f.txt").read_text(encoding="utf-8") == "two"


def test_rollback_unknown_checkpoint(store, run_with_ws):
    with pytest.raises(CheckpointError):
        CheckpointManager(store).rollback(checkpoint="nope")


def test_rollback_without_checkpoints(store, run_with_ws):
    with pytest.raises(CheckpointError):
        CheckpointManager(store).rollback()