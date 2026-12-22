import json
import re
from pathlib import Path

import pytest

from wishboard.circuit import expected_pin_net_map, minimal_blinky_ir
from wishboard.driver import (
    DEFAULT_AUTOROUTE_WIDTHS,
    DriverError,
    LcedaDriver,
    classify_autoroute,
    compare_netlists,
    decode_bom_bytes,
    merge_netlists,
    parse_bom_file,
    parse_bom_text,
    parse_pcb_drc_result,
    parse_protel2,
    parse_sch_drc,
    run_build,
    scaffold_project,
    select_board,
    skeleton_index,
)
from wishboard.lceda import Envelope


SCH_NET = """[
C1
CAP-0603
0.1uF
]
[
R1
RES-0603
10k
]
(
VCC 
C1-1 CAP-0603-1 Passive
R1-1 RES-0603-1 Passive
)
(
GND 
C1-2 CAP-0603-2 Passive
R1-2 RES-0603-2 Passive
)
"""

# 与原理图同网络但引脚类型不同（PCB 只有 Passive），对比时应视为一致
PCB_NET = """[
C1
CAP-0603
0.1uF
]
(
VCC 
R1-1 RES-0603-1 Passive
C1-1 CAP-0603-1 Passive
)
(
GND 
R1-2 RES-0603-2 Passive
C1-2 CAP-0603-2 Passive
)
"""


def test_skeleton_index_and_scaffold_idempotent(tmp_path):
    idx = skeleton_index("Wish Board/1", "desc")
    assert idx["name"] == "Wish Board/1"
    assert idx["boards"] == [] and idx["format"] == "folder"
    assert idx["pcb_count"] == 0 and idx["content"] == "desc"
    p = scaffold_project(tmp_path, name="My:Board", description="hello")
    assert p.name == "My_Board.eprj3" and p.is_file()
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["name"] == "My_Board" and data["content"] == "hello"
    p.write_text('{"custom": true}', encoding="utf-8")
    assert scaffold_project(tmp_path, name="My:Board") == p
    assert json.loads(p.read_text(encoding="utf-8")) == {"custom": True}


def test_parse_protel2_ignores_pin_type_and_merges_pages():
    nets = parse_protel2(SCH_NET)
    assert nets["VCC"] == {"C1-1", "R1-1"}
    assert nets["GND"] == {"C1-2", "R1-2"}
    merged = merge_netlists(nets, {"VCC": {"U1-8"}, "3V3": {"U1-1"}})
    assert merged["VCC"] == {"C1-1", "R1-1", "U1-8"} and merged["3V3"] == {"U1-1"}


def test_compare_netlists_reports_all_mismatch_kinds():
    sch = parse_protel2(SCH_NET)
    pcb = parse_protel2(PCB_NET)
    assert compare_netlists(sch, pcb)["mismatches"] == 0
    bad_pcb = {
        "VCC": {"C1-1"},          # 少引脚 → differing
        "GND": {"C1-2", "R1-2"},
        "EXTRA": {"J1-1"},        # only_pcb
    }
    cmp = compare_netlists(sch, bad_pcb)
    assert cmp["only_sch"] == [] and cmp["only_pcb"] == ["EXTRA"] and cmp["differing"] == ["VCC"]
    assert cmp["mismatches"] == 2
    cmp2 = compare_netlists(sch, {"VCC": {"C1-1", "R1-1"}, "GND": {"C1-2", "R1-2"}})
    assert cmp2["mismatches"] == 0


def test_parse_sch_drc_filters_by_type():
    res = parse_sch_drc([
        {"type": "fatalError", "rule": "R1"},
        {"type": "error", "rule": "R1"},
        {"type": "error", "rule": "R2"},
        {"type": "warn", "rule": "W1"},
    ])
    assert res["errors"] == 3 and res["fatal_errors"] == 1 and res["warnings"] == 1
    assert res["by_rule"] == {"R1": 2, "R2": 1, "W1": 1}
    assert res["strict_passed"] is False
    with pytest.raises(DriverError):
        parse_sch_drc({"not": "a list"})


def test_parse_pcb_drc_detailed_incomplete_and_verbose():
    passed = parse_pcb_drc_result({"state": "passed", "totalCount": 0, "failedItems": 0, "groups": [], "violations": []})
    assert passed["passed"] and passed["errors"] == 0 and not passed["incomplete"]
    failed = parse_pcb_drc_result({
        "state": "failed", "totalCount": 3, "failedItems": 1,
        "groups": [{"name": "Clearance", "count": 2}, {"name": "Physical", "count": 0}],
        "violations": [{"ruleName": "Clearance", "errorType": "short", "explanation": "too close"}],
    })
    assert failed["errors"] == 3 and failed["incomplete"] is True and failed["passed"] is False
    assert failed["groups"] == [{"name": "Clearance", "count": 2}]
    assert failed["sample"][0]["ruleName"] == "Clearance"
    # checkDetailed 抛错但有旧结果：不能当作通过
    err = parse_pcb_drc_result({"state": "passed", "totalCount": 0, "failedItems": 0, "groups": []},
                               mode="detailed_error", drc_error="INCOMPLETE_RESULT")
    assert err["passed"] is False and err["incomplete"] is True and err["errors"] >= 1
    # 连旧结果都没有
    none = parse_pcb_drc_result(None, mode="error", drc_error="NO_RESULT")
    assert none["state"] == "incomplete" and none["errors"] >= 1 and none["passed"] is False
    # verbose 分组树兜底
    verbose = parse_pcb_drc_result([{"name": "A", "list": ["x", "y"]}, {"name": "B", "errors": []}], mode="verbose")
    assert verbose["errors"] == 2 and verbose["passed"] is False
    ok_verbose = parse_pcb_drc_result([], mode="verbose")
    assert ok_verbose["passed"] is True and ok_verbose["errors"] == 0


def test_bom_parse_utf16_tsv(tmp_path):
    text = "\t".join(["No.", "Quantity", "Comment", "Designator", "Footprint", "Manufacturer Part", "Supplier Part", "Supplier"]) + "\n"
    text += "\t".join(["1", "2", "100nF", "C1,C2", "C0603", "CAP-100N", "C14663", "LCSC"]) + "\n"
    text += "\t".join(["2", "1", "10k", "R1", "R0603", "", "", ""]) + "\n"
    raw = b"\xff\xfe" + text.encode("utf-16-le")
    assert "C1,C2" in decode_bom_bytes(raw)
    p = tmp_path / "bom.csv"
    p.write_bytes(raw)
    bom = parse_bom_file(p)
    assert bom["row_count"] == 2 and bom["total_quantity"] == 3
    assert bom["missing_supplier_part"] == ["R1"]
    assert bom["supplier_parts"] == ["C14663"]
    assert bom["lines"][0]["designator"] == "C1,C2" and bom["lines"][0]["quantity"] == 2
    assert parse_bom_text("")["row_count"] == 0


def _raw_auto(job_state="completed", timed_out=False, rat_after=0, drc=None, nets=None, error=None):
    nets = nets if nets is not None else [{"net": "VCC", "length": 120.5}, {"net": "GND", "length": 80}]
    return {
        "ok": True,
        "pcb": {"name": "PCB1", "uuid": "pcb1"},
        "job": {"jobId": "job-1", "state": job_state, "progress": 100 if job_state == "completed" else 40,
                "error": error, "partial": None, "elapsed_ms": 900, "timed_out": timed_out,
                "timeline": [{"t": 0, "state": "running", "progress": 2}]},
        "log": {"progress": 100, "logCount": 3, "tail": [{"message": "已写回：过孔 4、导线 10"}]},
        "before": {"ratlines": {"total": 5, "nets": ["VCC", "GND"]}, "nets": nets, "vias": 0, "tracks": {"count": 0}},
        "after": {"ratlines": {"total": rat_after, "nets": ["VCC"] if rat_after else []}, "nets": nets, "vias": 4,
                  "tracks": {"count": 10, "min_width_mil": 10, "max_width_mil": 16}},
        "drc": drc or {"mode": "detailed", "state": "passed", "totalCount": 0, "failedItems": 0, "groups": [], "sample": []},
        "screenshot": {"saved": True, "path": "/tmp/pcb_autoroute.png", "size": 123},
    }


def test_classify_autoroute_pass_partial_failed():
    raw = _raw_auto()
    res = classify_autoroute(raw, widths=DEFAULT_AUTOROUTE_WIDTHS)
    assert res["status"] == "pass" and res["reasons"] == []
    assert res["before"]["ratlines"] == 5 and res["after"]["ratlines"] == 0
    assert res["screenshot"] == "/tmp/pcb_autoroute.png"
    assert res["log_tail"] == ["已写回：过孔 4、导线 10"]
    assert res["drc"]["passed"] is True

    partial_rat = classify_autoroute(_raw_auto(rat_after=2))
    assert partial_rat["status"] == "partial" and any("飞线" in r for r in partial_rat["reasons"])

    drc_failed = _raw_auto(drc={"mode": "detailed", "state": "failed", "totalCount": 2, "failedItems": 0, "groups": [{"name": "Clearance", "count": 2}]})
    partial_drc = classify_autoroute(drc_failed)
    assert partial_drc["status"] == "partial" and partial_drc["drc"]["errors"] == 2

    incomplete = _raw_auto(drc={"mode": "detailed_error", "error": "INCOMPLETE_RESULT", "state": "incomplete", "totalCount": 0, "failedItems": 1})
    assert classify_autoroute(incomplete)["status"] == "partial"
    assert classify_autoroute(incomplete)["drc"]["incomplete"] is True

    zero_nets = _raw_auto(nets=[])
    res_zero = classify_autoroute(zero_nets)
    assert res_zero["status"] == "partial" and any("网络数为 0" in r for r in res_zero["reasons"])

    failed = classify_autoroute(_raw_auto(job_state="failed", error={"code": "AUTO_ROUTE_FAILED", "message": "no board outline"}))
    assert failed["status"] == "failed" and any("AUTO_ROUTE_FAILED" in r for r in failed["reasons"])

    timeout = classify_autoroute(_raw_auto(job_state="canceled", timed_out=True))
    assert timeout["status"] == "failed" and timeout["job"]["timed_out"] is True


def test_select_board_by_name_uuid_or_pcb_and_errors():
    tree = {"boards": [
        {"name": "B1", "uuid": "b1", "schematic": {"uuid": "s1", "pages": []}, "pcb": {"name": "PCB1", "uuid": "p1"}},
        {"name": "B2", "uuid": "b2", "schematic": {"uuid": "s2", "pages": []}, "pcb": {"name": "PCB2", "uuid": "p2"}},
    ], "schematics": [{"uuid": "s2", "pages": [{"name": "P1", "uuid": "pg1"}]}]}
    sel = select_board(tree)
    assert sel["board"] == "B2"  # 默认选第一块完整板（图页可从 schematics 兜底查到）
    assert select_board(tree, "b2")["board"] == "B2"
    assert select_board(tree, "PCB2")["board"] == "B2"
    with pytest.raises(DriverError):
        select_board(tree, "B1")  # B1 没有图页
    with pytest.raises(DriverError):
        select_board(tree, "nope")
    with pytest.raises(DriverError):
        select_board({"boards": []})


class FakeScriptClient:
    """按脚本特征返回业务 JSON 的假客户端，验证驱动层的调用编排。"""

    def __init__(self, tmp_path: Path, tree_incomplete_once: bool = False):
        self.tmp_path = tmp_path
        self.tree_incomplete_once = tree_incomplete_once
        self.opens = 0
        self.open_calls: list[tuple[Path, bool]] = []
        self.closed: list[str] = []
        self.codes: list[str] = []
        self.tree_calls = 0
        self.autoroute_payload = _raw_auto()
        self.sch_netlist = SCH_NET
        self.pcb_netlist = PCB_NET
        self.sch_violations = [{"type": "warn", "rule": "W1", "net": "VCC"}]
        self.sch_pins: dict[str, dict] | None = None

    def open(self, path, headless=True):
        self.opens += 1
        self.open_calls.append((Path(path), headless))
        return Envelope(ok=True, value={"sessionId": f"sess-{self.opens}"})

    def session_close(self, session, destroy=True):
        self.closed.append(session)
        return Envelope(ok=True, value={})

    def invoke(self, session, code="", args=None, timeout_ms=None):
        self.codes.append(code)
        if "const IR = " in code and "addNetFlag" in code and "sch_PrimitiveComponent" in code:
            if self.sch_pins is not None:
                comps = [{"designator": des, "pins": pins} for des, pins in self.sch_pins.items()]
            else:
                comps = [{"designator": c["designator"], "pins": {}} for c in minimal_blinky_ir()["components"]]
            return Envelope(ok=True, value={
                "ok": True, "projectId": "prj", "pageUuid": "pg1", "schematicUuid": "s1",
                "identity": {"projectId": "prj", "schematicName": "S1", "pageName": "P1"},
                "components": comps,
                "wires": [], "flags": [], "persist": {"ok": True},
            })
        if "const IR = " in code and "pcb_Document.importChanges" in code:
            pin_nets = expected_pin_net_map(minimal_blinky_ir())
            by_des: dict[str, list[dict]] = {}
            for ref, net in pin_nets.items():
                des, num = ref.split("-", 1)
                by_des.setdefault(des, []).append({"number": num, "net": net, "x": 0, "y": 0})
            return Envelope(ok=True, value={
                "ok": True, "pcb": {"name": "PCB1", "uuid": "p1"}, "imported": True,
                "outline": {"primitiveId": "o1", "layer": 11},
                "placed": [{"designator": des, "primitiveId": f"id-{des}", "pads": pads} for des, pads in by_des.items()],
            })
        if "getCurrentProjectInfo" in code:
            self.tree_calls += 1
            board = {"name": "Board1", "uuid": "b1", "schematic": {"name": "S1", "uuid": "s1", "pages": []}, "pcb": None}
            if not (self.tree_incomplete_once and self.tree_calls == 1):
                board = {"name": "Board1", "uuid": "b1",
                         "schematic": {"name": "S1", "uuid": "s1", "pages": [{"name": "P1", "uuid": "pg1"}]},
                         "pcb": {"name": "PCB1", "uuid": "p1"}}
            return Envelope(ok=True, value={
                "ok": True, "ready": True,
                "info": {"uuid": "prj", "name": "WishBoard", "friendlyName": "WishBoard", "description": ""},
                "boards": [board],
                "schematics": [{"name": "S1", "uuid": "s1", "pages": board["schematic"]["pages"]}],
                "pcbs": [{"name": "PCB1", "uuid": "p1"}] if board["pcb"] else [],
                "pages": board["schematic"]["pages"],
            })
        if "sch_Drc.check" in code:
            return Envelope(ok=True, value={"ok": True, "tabId": "t-sch", "violations": self.sch_violations, "netlist": self.sch_netlist})
        if "startAutoRouting" in code:
            shot = self._embedded_path(code, "const path = ")
            if shot:
                shot.parent.mkdir(parents=True, exist_ok=True)
                shot.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
                self.autoroute_payload["screenshot"] = {"saved": True, "path": str(shot), "size": shot.stat().st_size}
            return Envelope(ok=True, value=dict(self.autoroute_payload))
        if "getRatlines" in code and "measureNow" in code and "startAutoRouting" not in code:
            return Envelope(ok=True, value={
                "ok": True, "pcb": {"name": "PCB1", "uuid": "p1"},
                "measure": {
                    "ratlines": {"total": 0, "connections": 0, "nets": []},
                    "nets": [{"net": "GND", "length": 12.5}, {"net": "VCC", "length": 30.0}],
                    "vias": 2,
                    "tracks": {"count": 5, "min_width_mil": 10, "max_width_mil": 24},
                },
                "drc": {"mode": "detailed", "state": "passed", "totalCount": 0, "failedItems": 0, "groups": [], "sample": []},
            })
        if "checkDetailed" in code:
            return Envelope(ok=True, value={
                "ok": True, "tabId": "t-pcb", "mode": "detailed",
                "drc": {"state": "passed", "totalCount": 0, "failedItems": 0, "groups": [], "violations": []},
                "drcError": None, "netlist": self.pcb_netlist,
            })
        if "getGerberFile" in code:
            out_dir = self._embedded_path(code, "const outDir = ")
            out_dir.mkdir(parents=True, exist_ok=True)
            payloads = {
                "gerber": ("gerber.zip", b"PK\x03\x04dummy"),
                "bom": ("bom.csv", b"\xff\xfe" + (
                    "No.\tQuantity\tComment\tDesignator\tFootprint\tManufacturer Part\tSupplier Part\tSupplier\n"
                    "1\t2\t100nF\tC1,C2\tC0603\tCAP-100N\tC14663\tLCSC\n"
                    "2\t1\t10k\tR1\tR0603\t\t\t\n"
                ).encode("utf-16-le")),
                "pick_and_place": ("pick_and_place.csv", b"\xff\xfe" + "Designator\tMid X\nR1\t1.0\n".encode("utf-16-le")),
                "pcb_netlist": ("pcb_netlist.net", PCB_NET.encode("utf-8")),
                "pcb_pdf": ("pcb_doc.pdf", b"%PDF-1.4 dummy"),
                "pcb_png": ("pcb.png", b"\x89PNG\r\n\x1a\nPCB"),
                "schematic_png": ("schematic.png", b"\x89PNG\r\n\x1a\nSCH"),
            }
            files = {}
            for key, (name, data) in payloads.items():
                path = out_dir / name
                path.write_bytes(data)
                files[key] = {"saved": True, "path": str(path), "size": len(data), "type": "x"}
            return Envelope(ok=True, value={"ok": True, "pcb": {"name": "PCB1", "uuid": "p1"}, "files": files})
        if "openDocument" in code and "waitForDocumentReady" in code:
            return Envelope(ok=True, value={"ok": True, "tabId": "t-doc", "ready": True})
        return Envelope(ok=True, value={"ok": True})

    @staticmethod
    def _embedded_path(code: str, prefix: str) -> Path:
        m = re.search(re.escape(prefix) + r'("(?:[^"\\]|\\.)*")', code)
        assert m, f"missing embedded path after {prefix!r}"
        return Path(json.loads(m.group(1)))


def test_driver_init_project_reopens_skeleton_once(tmp_path):
    client = FakeScriptClient(tmp_path, tree_incomplete_once=True)
    drv = LcedaDriver(client)
    res = drv.init_project(tmp_path / "ws", name="WbTest", description="wish")
    p = Path(res["project_path"])
    assert p.is_file() and p.name == "WbTest.eprj3"
    assert res["session_id"] == "sess-2"
    assert client.closed == ["sess-1"]
    assert len(client.open_calls) == 2 and all(headless for _, headless in client.open_calls)
    assert res["tree"]["boards"][0]["pcb"]["name"] == "PCB1"
    assert res["tree"]["boards"][0]["schematic"]["pages"][0]["uuid"] == "pg1"


def test_driver_collect_d3_writes_evidence_and_netlists(tmp_path):
    client = FakeScriptClient(tmp_path)
    drv = LcedaDriver(client)
    res = drv.collect_d3("sess-x", out_dir=tmp_path / "artifacts")
    ev = res["evidence"]
    assert ev["erc"]["errors"] == 0 and ev["erc"]["warnings"] == 1
    assert ev["erc"]["pages"][0]["name"] == "P1"
    assert ev["drc"]["passed"] is True and ev["drc"]["errors"] == 0
    assert ev["netlist"]["sch_nets"] == 2 and ev["netlist"]["pcb_nets"] == 2 and ev["netlist"]["mismatches"] == 0
    assert (tmp_path / "artifacts" / "sch_netlist_p1.net").is_file()
    assert (tmp_path / "artifacts" / "pcb_netlist.net").is_file()


def test_driver_export_artifacts_bom_and_screenshots(tmp_path):
    client = FakeScriptClient(tmp_path)
    drv = LcedaDriver(client)
    out = tmp_path / "artifacts"
    shots = tmp_path / "screenshots"
    res = drv.export_artifacts("sess-x", out, screenshots_dir=shots, prefix="demo")
    names = {f["name"] for f in res["files"]}
    assert {"gerber.zip", "bom.csv", "pick_and_place.csv", "pcb_netlist.net", "pcb_doc.pdf",
            "pcb.png", "schematic.png", "bom_summary.json"} <= names
    assert res["failures"] == []
    assert res["bom"]["row_count"] == 2 and res["bom"]["missing_supplier_part"] == ["R1"]
    assert res["assets"]["pcb_png"] == "pcb.png" and res["assets"]["gerber"] == "gerber.zip"
    assert (shots / "pcb.png").is_file() and (shots / "schematic.png").is_file()
    assert len(res["screenshots"]) == 2


def test_driver_autoroute_and_width_override(tmp_path):
    client = FakeScriptClient(tmp_path)
    drv = LcedaDriver(client)
    shot = tmp_path / "artifacts" / "pcb_autoroute.png"
    res = drv.autoroute("sess-x", mode="keep", timeout_s=20, screenshot_path=shot, widths={"signal": 12})
    assert res["status"] == "pass" and res["reasons"] == []
    assert res["screenshot"] == str(shot) and shot.is_file()
    assert res["widths_mil"]["signal"] == 12 and res["widths_mil"]["power_5v"] == 24
    code = client.codes[-1]
    assert "startAutoRouting" in code and "ULTRA_FAST" in code and "signal\": 12" in code
    with pytest.raises(DriverError):
        drv.autoroute("sess-x", mode="bad")
    with pytest.raises(DriverError):
        drv.autoroute("sess-x", widths={"unknown": 1})


def test_driver_measure_current_is_read_only(tmp_path):
    client = FakeScriptClient(tmp_path)
    drv = LcedaDriver(client)
    res = drv.measure_current("sess-x")
    assert res["status"] == "pass" and res["reasons"] == []
    assert res["mode"] == "measure_current" and res["read_only"] is True
    assert res["measure"]["ratlines"] == 0 and res["measure"]["vias"] == 2
    assert res["measure"]["tracks"]["count"] == 5
    assert res["measure"]["nets"] == 2 and res["measure"]["routed_nets"] == 2
    assert res["measure"]["total_length_mil"] == 42.5
    assert res["drc"]["passed"] is True and res["drc"]["errors"] == 0
    code = client.codes[-1]
    assert "getRatlines" in code and "filter(g => g.count > 0)" in code
    assert "startAutoRouting" not in code and "cancelAutoJob" not in code


def test_driver_business_failure_raises(tmp_path):
    class FailingClient(FakeScriptClient):
        def invoke(self, session, code="", args=None, timeout_ms=None):
            return Envelope(ok=True, value={"ok": False, "error": "openDocument 返回空"})

    drv = LcedaDriver(FailingClient(tmp_path))
    with pytest.raises(DriverError):
        drv.activate_document("s", "bad-uuid")


MIN_NET = """(
VCC 
J1-1 P
C1-1 P
R1-1 P
)
(
GND 
J1-2 P
C1-2 P
D1-2 P
)
(
LED_A 
R1-2 P
D1-1 P
)
"""


def test_driver_build_minimal_success_and_guards(tmp_path):
    client = FakeScriptClient(tmp_path)
    client.sch_netlist = MIN_NET
    client.pcb_netlist = MIN_NET
    drv = LcedaDriver(client)
    res = drv.build_minimal("sess-x")
    assert res["ir_id"] == "minimal_blinky"
    assert res["erc"]["errors"] == 0 and res["erc"]["warnings"] == 1
    assert res["sch_netlist"]["mismatches"] == 0 and res["pcb_netlist"]["mismatches"] == 0
    assert res["pcb"]["outline"]["layer"] == 11 and res["pad_nets_verified"] is True
    assert any("addNetFlag" in c for c in client.codes)
    assert any("pcb_Document.importChanges" in c for c in client.codes)

    # 库器件存在未声明去向的引脚（既不在 nets 也未在 no_connects）：写后语义校验拦截，不导入 PCB
    missing = FakeScriptClient(tmp_path)
    missing.sch_pins = {"J1": {"1": {}, "2": {}, "3": {}}}
    with pytest.raises(DriverError, match="未声明去向"):
        LcedaDriver(missing).build_minimal("sess-x")
    assert not any("pcb_Document.importChanges" in c for c in missing.codes)

    # 显式列入 no_connects 的引脚可通过语义校验与焊盘空网络对账
    nc = FakeScriptClient(tmp_path)
    nc.sch_netlist = MIN_NET
    nc.pcb_netlist = MIN_NET
    nc.sch_pins = {"J1": {"1": {}, "2": {}, "3": {}}, **{c["designator"]: {} for c in minimal_blinky_ir()["components"][1:]}}
    ir = minimal_blinky_ir()
    ir["schematic"]["no_connects"] = ["J1-3"]
    assert LcedaDriver(nc).build_minimal("sess-x", ir=ir)["ir_id"] == "minimal_blinky"

    # 原理图网表与 IR 不一致：立即中止，绝不导入 PCB
    bad_sch = FakeScriptClient(tmp_path)
    bad_sch.sch_netlist = MIN_NET.replace("R1-1 P\n", "")
    with pytest.raises(DriverError, match="原理图网表与 IR 不一致"):
        LcedaDriver(bad_sch).build_minimal("sess-x")
    assert not any("pcb_Document.importChanges" in c for c in bad_sch.codes)

    # ERC 有 error：立即中止，绝不导入 PCB
    bad_erc = FakeScriptClient(tmp_path)
    bad_erc.sch_netlist = MIN_NET
    bad_erc.sch_violations = [{"type": "error", "rule": "SHORT"}]
    with pytest.raises(DriverError, match="原理图 ERC 未通过"):
        LcedaDriver(bad_erc).build_minimal("sess-x")
    assert not any("pcb_Document.importChanges" in c for c in bad_erc.codes)

    # PCB 焊盘网络与 IR 不一致：报错
    class BadPadClient(FakeScriptClient):
        def invoke(self, session, code="", args=None, timeout_ms=None):
            env = super().invoke(session, code=code, args=args, timeout_ms=timeout_ms)
            if "pcb_Document.importChanges" in code and isinstance(env.value, dict) and env.value.get("ok"):
                env.value["placed"][0]["pads"][0]["net"] = "WRONG"
            return env

    bad_pad = BadPadClient(tmp_path)
    bad_pad.sch_netlist = MIN_NET
    bad_pad.pcb_netlist = MIN_NET
    with pytest.raises(DriverError, match="PCB 焊盘网络与 IR 不一致"):
        LcedaDriver(bad_pad).build_minimal("sess-x")


def test_schematic_sheet_template_gets_dedicated_designator_before_parts(tmp_path):
    """图纸模板不能占用 U1 默认位号，否则真实器件 U1（如 LDO）会 DUPLICATE_DESIGNATOR。"""
    client = FakeScriptClient(tmp_path)
    client.sch_netlist = MIN_NET
    client.pcb_netlist = MIN_NET
    LcedaDriver(client).build_minimal("sess-x")
    code = next(c for c in client.codes if "const IR = " in c and "addNetFlag" in c)
    assert "designator: 'SHEET'" in code
    assert "primitiveId: placedSheet.primitiveId" in code
    assert "if (!renamedSheet || !renamedSheet.ok)" in code
    assert code.index("designator: 'SHEET'") < code.index("for (const c of IR.components)")


def test_run_build_writes_ir_and_events(store, run_with_ws, monkeypatch):
    rid = run_with_ws["id"]
    store.update_state(rid, session_id="sess-x")

    def fake_build(self, session, ir=None, pcb_name=None):
        assert session == "sess-x"
        ir = ir or minimal_blinky_ir()
        return {
            "ir_id": ir["id"], "ir_version": ir["version"],
            "schematic": {"components": ir["components"]},
            "erc": {"errors": 0, "warnings": 0},
            "sch_netlist": {"nets": ir["nets"]},
            "pcb": {"placed": [{} for _ in ir["components"]]},
            "pcb_netlist": {"nets": ir["nets"]},
            "pre_route_drc": {}, "pad_nets_verified": True, "recorded_at": "now",
        }

    monkeypatch.setattr(LcedaDriver, "build_minimal", fake_build)
    res = run_build(store, rid, checkpoint=False)
    assert res["run_id"] == rid
    art = store.run_dir(rid) / "artifacts"
    assert (art / "circuit_ir.json").is_file() and (art / "build.json").is_file()
    saved_ir = json.loads((art / "circuit_ir.json").read_text(encoding="utf-8"))
    assert saved_ir["id"] == "minimal_blinky"
    events = store.read_events(rid)
    assert any(e["kind"] == "lceda_build" for e in events)
    with pytest.raises(DriverError, match="未知的内置电路"):
        run_build(store, rid, circuit="nope", checkpoint=False)

    # 外部 IR：写入前校验、写后落盘自定义 IR，事件按 IR id 记录
    custom = minimal_blinky_ir()
    custom["id"] = "external_blinky"
    custom["title"] = "外部 IR 测试"
    res2 = run_build(store, rid, ir=custom, ir_source="board.json", checkpoint=False)
    assert res2["ir_id"] == "external_blinky"
    saved_custom = json.loads((art / "circuit_ir.json").read_text(encoding="utf-8"))
    assert saved_custom["id"] == "external_blinky"
    events2 = store.read_events(rid)
    assert any("external_blinky" in e.get("message", "") for e in events2)

    # 非法外部 IR：在创建检查点/打开会话前直接报错，不写文件不碰 EDA
    bad_ir = minimal_blinky_ir()
    bad_ir["nets"]["VCC"] = ["J1-1"]  # 少于 2 个引脚
    with pytest.raises(DriverError, match="电路 IR 校验失败"):
        run_build(store, rid, ir=bad_ir, checkpoint=True)
    with pytest.raises(DriverError, match="二选一"):
        run_build(store, rid, circuit="minimal_blinky", ir=minimal_blinky_ir(), checkpoint=False)
    with pytest.raises(DriverError, match="ir 必须是 JSON 对象"):
        run_build(store, rid, ir=["not", "an", "object"], checkpoint=False)