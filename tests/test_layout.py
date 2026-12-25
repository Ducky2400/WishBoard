import json
import os
import subprocess
import sys
from pathlib import Path

from wishboard.layout import (
    Outline,
    check_layout,
    check_pcb_file,
    load_snapshot,
    text_bbox,
)

ROOT = Path(__file__).resolve().parents[1]


def _outline(width=1000, height=800, radius=20):
    return Outline("rounded_rect", bbox=(0, 0, width, height), radius=radius)


def _comp(des, bbox, **kw):
    base = {
        "designator": des,
        "footprint": "R0603",
        "x": (bbox[0] + bbox[2]) / 2,
        "y": (bbox[1] + bbox[3]) / 2,
        "angle": 0,
        "bbox": tuple(bbox),
        "pads": [],
        "is_connector": False,
        "is_usb": False,
        "is_rework": False,
    }
    base.update(kw)
    return base


def _snap(comps, strings=None, outline=None, tracks=None, vias=None):
    return {
        "path": "synthetic.epcb2",
        "outline": outline or _outline(),
        "components": comps,
        "strings": strings or [],
        "board_holes": [],
        "tracks": tracks or [],
        "vias": vias or [],
    }


def _track(x1, y1, x2, y2, layer=1, net="N1"):
    return {"layer": layer, "net": net, "start": (x1, y1), "end": (x2, y2), "width_mil": 8.0}


def _codes(report):
    return [f["code"] for f in report["findings"]]


def test_good_layout_passes_all_checks():
    snap = _snap([
        _comp("R1", (100, 100, 200, 160)),
        _comp("C1", (240, 100, 320, 160)),
    ], strings=[{
        "text": "R1", "x": 150, "y": 220, "layer": 3,
        "font_size": 40, "stroke_width": 8, "origin": "CENTER_MIDDLE", "angle": 0,
    }])
    r = check_layout(snap)
    assert r["ok"] is True
    assert r["summary"]["status"] == "pass"
    assert [c["status"] for c in r["checks"]] == ["pass"] * len(r["checks"])


def test_overlap_and_clearance_levels():
    comps = [
        _comp("R1", (100, 100, 200, 160)),
        _comp("C1", (195, 100, 280, 160)),     # 与 R1 重叠
        _comp("C2", (300, 100, 380, 160)),     # 与 C1 间隙 20 -> pass? 300-280=20 边界通过
        _comp("C3", (399, 100, 470, 160)),     # 与 C2 间隙 19 -> <20 fail
        _comp("C4", (500, 100, 560, 160)),     # 与 C3 间隙 30，普通 SMT -> pass
    ]
    r = check_layout(_snap(comps))
    codes = _codes(r)
    assert "overlap" in codes
    assert any(f["code"] == "clearance" and f["parts"] == ["C2", "C3"] for f in r["findings"])
    assert not any(f["code"] == "rework_clearance" for f in r["findings"])
    assert r["ok"] is False

    # 返修件间隙 30mil：达到 SMT 基线但低于 40mil 目标 -> warn，不改变 ok?
    # 加一个普通失败项以保持 ok=False，再单独验证纯 warn 场景
    r2 = check_layout(_snap([
        _comp("R1", (100, 100, 200, 160)),
        _comp("SW1", (230, 100, 300, 160), is_rework=True),  # 间隙 30 -> warn
    ]))
    assert r2["ok"] is True
    assert r2["summary"]["warns"] == 1
    assert _codes(r2) == ["rework_clearance"]
    assert r2["summary"]["status"] == "warn"


def test_outside_board_and_connector_edge():
    r = check_layout(_snap([
        _comp("R1", (950, 700, 1050, 850)),
        _comp("J9", (400, 350, 500, 420), footprint="HDR-TH_4P", is_connector=True),
    ]))
    assert "outside_board" in _codes(r)
    assert "connector_not_on_edge" in _codes(r)


def test_rounded_corner_and_polygon_outline():
    out = _outline(1000, 800, radius=50)
    assert out.contains_bbox((60, 60, 200, 200))
    assert not out.contains_bbox((0, 0, 20, 20))  # 落在圆角弧外
    poly = Outline("polygon", bbox=(0, 0, 500, 500),
                   points=[(0, 0), (500, 0), (500, 500), (0, 500)])
    assert poly.contains_bbox((50, 50, 300, 300))
    assert not poly.contains_bbox((450, 450, 550, 500))


def test_usb_opening_direction():
    pad = lambda y: {"num": "A1", "layer": 1, "bbox": (490, y - 5, 510, y + 5), "hole": 0, "center": (500, y)}
    good = _comp("J1", (400, 720, 600, 790), footprint="USB-C_SMD", is_connector=True,
                 is_usb=True, pads=[pad(730)])
    # 开口由 body 中心 - 信号焊盘质心推断：body 中心 755 > 730 -> 朝上（top 边）
    r = check_layout(_snap([good]))
    assert r["ok"] is True, r["findings"]

    bad = _comp("J1", (400, 720, 600, 790), footprint="USB-C_SMD", is_connector=True,
                is_usb=True, pads=[pad(775)])  # 焊盘在上，推断开口朝下（远离 top 边）
    r2 = check_layout(_snap([bad]))
    assert "usb_opening_away" in _codes(r2)
    assert r2["ok"] is False


def test_silk_outside_pad_and_text_overlap():
    comp = _comp("R1", (400, 400, 500, 460))
    comp["pads"] = [{"num": "1", "layer": 1, "bbox": (410, 410, 450, 450), "hole": 0, "center": (430, 430)}]
    strings = [
        {"text": "OUTSIDE", "x": 5, "y": 400, "layer": 3, "font_size": 40,
         "stroke_width": 4, "origin": "CENTER_MIDDLE", "angle": 0},
        {"text": "R1", "x": 420, "y": 430, "layer": 3, "font_size": 30,
         "stroke_width": 4, "origin": "CENTER_MIDDLE", "angle": 0},
        {"text": "X", "x": 425, "y": 432, "layer": 3, "font_size": 30,
         "stroke_width": 4, "origin": "CENTER_MIDDLE", "angle": 0},
    ]
    r = check_layout(_snap([comp], strings=strings))
    codes = _codes(r)
    assert "silk_outside" in codes
    assert "silk_over_pad" in codes
    assert "silk_text_overlap" in codes


def test_track_angles_must_be_multiples_of_45_degrees():
    good = _snap([], tracks=[
        _track(0, 0, 100, 0),        # 0°
        _track(100, 0, 200, 100),    # 45°
        _track(200, 100, 200, 200),  # 90°
        _track(200, 200, 100, 300),  # 135°
    ])
    r = check_layout(good)
    assert r["ok"] is True, r["findings"]
    l6 = [c for c in r["checks"] if c["id"] == "L6"][0]
    assert l6["status"] == "pass"
    assert r["summary"]["tracks"] == 4

    bad = _snap([], tracks=[
        _track(0, 0, 100, 0, net="OK"),
        _track(0, 0, 100, 10, net="N1"),   # 5.7° off
        _track(0, 0, 100, 46, net="N1"),   # 1° off from 45°
        _track(0, 0, -70, 70, layer=16, net="N2"),  # 135° exactly, should pass
    ])
    r2 = check_layout(bad)
    assert r2["ok"] is False
    assert [c for c in r2["checks"] if c["id"] == "L6"][0]["status"] == "fail"
    hits = [f for f in r2["findings"] if f["code"] == "track_off_45"]
    assert len(hits) == 1  # 同一 (layer, net) 聚合为一条
    assert hits[0]["net"] == "N1" and hits[0]["segments"] == 2
    assert hits[0]["max_deviation_deg"] > 5.0


def test_process_limits_vias_and_trace_width():
    # 官方工艺下限：过孔外径 ≥17.7mil（0.45mm）、内径 ≥7.9mil（0.2mm）、线宽 ≥3.5mil
    bad = _snap([], vias=[
        {"x": 100, "y": 100, "diameter_mil": 16.0, "hole_mil": 12.0, "net": "3V3"},
        {"x": 200, "y": 100, "diameter_mil": 16.0, "hole_mil": 12.0, "net": "GND"},
        {"x": 300, "y": 100, "diameter_mil": 16.0, "hole_mil": 6.0, "net": "GND"},
    ], tracks=[_track(0, 700, 100, 700, net="N1")])
    bad["tracks"][0]["width_mil"] = 3.0
    r = check_layout(bad)
    codes = _codes(r)
    assert "via_outer_too_small" in codes
    assert "via_hole_too_small" in codes
    assert "track_too_thin" in codes
    thin = [f for f in r["findings"] if f["code"] == "via_outer_too_small"]
    assert sum(f["count"] for f in thin) == 3
    assert thin[0]["via_diameter_mil"] == 16.0 and thin[0]["via_hole_mil"] == 12.0
    assert [c for c in r["checks"] if c["id"] == "L8"][0]["status"] == "fail"

    good = _snap([], vias=[
        {"x": 100, "y": 100, "diameter_mil": 18.0, "hole_mil": 12.0, "net": "3V3"},
        {"x": 200, "y": 100, "diameter_mil": 24.0, "hole_mil": 12.0, "net": "GND"},
    ], tracks=[_track(0, 700, 100, 700, net="N1")])
    good["tracks"][0]["width_mil"] = 10.0
    r2 = check_layout(good)
    assert r2["ok"] is True, r2["findings"]
    assert [c for c in r2["checks"] if c["id"] == "L8"][0]["status"] == "pass"


def test_via_larger_than_pad_is_via_in_pad():
    pad = {"num": "1", "layer": 1, "bbox": (395, 395, 406, 406), "hole": 0, "center": (400.5, 400.5)}
    comp = _comp("U1", (380, 380, 420, 420), footprint="QFN", pads=[pad])
    snap = _snap([comp], vias=[
        {"x": 400.5, "y": 400.5, "diameter_mil": 18.0, "hole_mil": 12.0, "net": "GND"},
    ])
    r = check_layout(snap)
    hit = [f for f in r["findings"] if f["code"] == "via_in_pad"]
    assert hit and hit[0]["owner"] == "U1" and hit[0]["pad_short_mil"] == 11.0
    assert r["ok"] is False


def test_corner_turn_flags_right_angle_and_reversal():
    snap = _snap([], tracks=[
        _track(0, 0, 100, 0, net="N1"),
        _track(100, 0, 100, 100, net="N1"),      # 直角
        _track(100, 100, 200, 100, net="N1"),    # 直角
    ])
    r = check_layout(snap)
    hits = [f for f in r["findings"] if f["code"] == "corner_right_angle"]
    assert hits and hits[0]["corners"] == 2
    assert hits[0]["max_turn_deg"] == 90.0
    assert r["ok"] is False

    ok = _snap([], tracks=[
        _track(0, 200, 100, 300, net="N2"),      # 45°
        _track(100, 300, 200, 300, net="N2"),
    ])
    r2 = check_layout(ok)
    assert not [f for f in r2["findings"] if f["code"] in ("corner_right_angle", "corner_soft")]

    # 60° 软折：只 warn（该段本身也会被 L6 判非 45°）
    soft = _snap([], tracks=[
        _track(0, 500, 100, 500, net="N3"),
        _track(100, 500, 150, 587, net="N3"),    # 约 60°
    ])
    r3 = check_layout(soft)
    assert [f for f in r3["findings"] if f["code"] == "corner_soft"]


def test_corner_at_pad_center_is_excluded():
    comp = _comp("R1", (0, 0, 200, 100))
    comp["pads"] = [{"num": "1", "layer": 1, "bbox": (90, 40, 110, 60), "hole": 0, "center": (100, 50)}]
    snap = _snap([comp], tracks=[
        _track(100, 50, 100, 150, net="N1"),
        _track(100, 50, 200, 50, net="N1"),
    ])
    r = check_layout(snap)
    assert not [f for f in r["findings"] if f["code"] == "corner_right_angle"]


def test_t_junction_on_wire_middle():
    snap = _snap([], tracks=[
        _track(0, 0, 200, 0, net="N1"),
        _track(100, 0, 100, 100, net="N1"),      # 分支端点落在主线中段
    ])
    r = check_layout(snap)
    hits = [f for f in r["findings"] if f["code"] == "track_t_junction"]
    assert hits and hits[0]["junctions"] == 1
    assert r["ok"] is True                     # T 型分叉按 warn 计，不算硬失败


def test_trace_through_component_body():
    comp = _comp("U1", (300, 300, 400, 400), footprint="QFN")
    comp["pads"] = [
        {"num": "1", "layer": 1, "bbox": (295, 340, 305, 360), "hole": 0, "center": (300, 350)},
        {"num": "2", "layer": 1, "bbox": (395, 340, 405, 360), "hole": 0, "center": (400, 350)},
    ]
    snap = _snap([comp], tracks=[_track(250, 350, 450, 350, net="SIG")])
    r = check_layout(snap)
    hits = [f for f in r["findings"] if f["code"] == "track_through_component"]
    assert hits and hits[0]["part"] == "U1" and hits[0]["net"] == "SIG"

    # 从焊盘向外出线不算穿器件
    snap2 = _snap([comp], tracks=[_track(300, 350, 250, 350, net="SIG")])
    r2 = check_layout(snap2)
    assert not [f for f in r2["findings"] if f["code"] == "track_through_component"]


def test_parallel_same_net_redundant():
    snap = _snap([], tracks=[
        _track(0, 0, 200, 0, net="N1"),
        _track(0, 15, 200, 15, net="N1"),     # 间距 15 < 2W(16)，重叠 200 -> 命中
        _track(0, 100, 200, 100, net="N2"),  # 不同网络，不算
        _track(0, 300, 200, 300, net="N1"),  # 同网但离得远，不算
    ])
    r = check_layout(snap)
    hits = [f for f in r["findings"] if f["code"] == "track_parallel_same_net"]
    assert hits and hits[0]["pairs"] == 1
    assert r["ok"] is True                       # 并行冗余按 warn 计

    # 同一条折线的两段（共端点）不算并行双线
    ok = _snap([], tracks=[
        _track(0, 500, 100, 500, net="N3"),
        _track(100, 500, 200, 500, net="N3"),
    ])
    r2 = check_layout(ok)
    assert not [f for f in r2["findings"] if f["code"] == "track_parallel_same_net"]


def test_text_bbox_center_and_bottom_origin():
    bb = text_bbox({"text": "R1", "x": 100, "y": 50, "font_size": 20, "stroke_width": 2,
                    "origin": "CENTER_MIDDLE", "angle": 0})
    assert bb[0] < 100 < bb[2] and bb[1] < 50 < bb[3]
    bb2 = text_bbox({"text": "R1", "x": 100, "y": 50, "font_size": 20, "stroke_width": 2,
                     "origin": "LEFT_BOTTOM", "angle": 0})
    assert bb2[0] == 100 and bb2[1] == 50


def _write_epcb2(path: Path, connector_y: float = 930.0, with_string: bool = False) -> None:
    fp_objs = [
        {"docType": "FOOTPRINT", "uuid": "fp_usb", "editVersion": "4.1.128"},
        {"title": "USB-C_SMD-TYPE-C"},
        {"layerId": 3, "path": [-50, -50, "L", 50, -50, 50, 50, -50, 50, -50, -50]},
        {"layerId": 3, "path": [0, -40, "ARC", 90, 50, 0]},
        {"layerId": 1, "num": "A1", "centerX": 0, "centerY": -80,
         "defaultPad": {"padType": "RECT", "width": 10, "height": 20},
         "hole": {"width": 0, "height": 0}},
    ]
    pcb_objs = [
        {"docType": "PCB", "uuid": "pcb1", "editVersion": "4.1.128"},
        {"layerId": 11, "path": ["R", 0, 1000, 1000, 900, 0, 40]},
        {"type": "COMPONENT", "id": "c1", "ticket": 2},
        {"footprintPrimitives": True, "layerId": 1, "x": 500, "y": connector_y, "angle": 0},
        {"parentId": "c1", "layerId": 3, "key": "Footprint", "value": "fp_usb", "angle": 0},
        {"parentId": "c1", "layerId": 3, "key": "Designator", "value": "J1",
         "x": 520, "y": 850, "valueVisible": False, "fontSize": 20, "origin": "LEFT_BOTTOM", "angle": 0},
        {"layerId": 1, "netName": "N1", "startX": 100, "startY": 200,
         "endX": 150, "endY": 250, "width": 8},
    ]
    if with_string:
        pcb_objs.append({"layerId": 3, "x": 500, "y": 500, "text": "USB-C", "fontSize": 20,
                         "strokeWidth": 2, "origin": "CENTER_MIDDLE", "angle": 0})
    text = (
        '{"type":"DOCHEAD","ticket":1}||' + "".join(json.dumps(o) for o in fp_objs) + "\n"
        + '{"type":"DOCHEAD","ticket":2}||' + "".join(json.dumps(o) for o in pcb_objs) + "\n"
    )
    path.write_text(text, encoding="utf-8")


def test_parse_epcb2_snapshot_and_check(tmp_path):
    p = tmp_path / "PCB1.epcb2"
    _write_epcb2(p, connector_y=930.0)
    snap = load_snapshot(p)
    assert snap["outline"].bbox == (0.0, 100.0, 1000.0, 1000.0)
    assert snap["outline"].radius == 40.0
    assert len(snap["components"]) == 1
    c = snap["components"][0]
    assert c["designator"] == "J1"
    assert c["is_usb"] and c["is_connector"]
    assert c["bbox"] == (450.0, 880.0, 550.0, 980.0)
    assert c["pads"][0]["center"] == (500.0, 850.0)
    assert snap["tracks"] == [{
        "layer": 1, "net": "N1", "start": (100.0, 200.0),
        "end": (150.0, 250.0), "width_mil": 8.0,
    }]
    r = check_pcb_file(p)
    assert r["ok"] is True, r["findings"]
    assert r["summary"]["components"] == 1


def test_cli_layout_check_writes_artifact_and_exit_code(tmp_path):
    home = tmp_path / ".wb"
    good = tmp_path / "good.epcb2"
    bad = tmp_path / "bad.epcb2"
    _write_epcb2(good, connector_y=930.0)
    _write_epcb2(bad, connector_y=450.0)  # 离板边很远
    out = tmp_path / "layout.json"
    env = dict(os.environ)
    env["WISHBOARD_HOME"] = str(home)
    p = subprocess.run([sys.executable, "-m", "wishboard", "lceda", "layout-check", "--pcb", str(good),
                        "--out", str(out), "--json"], capture_output=True, text=True, encoding="utf-8",
                       cwd=str(ROOT), env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["ok"] is True
    assert "布局/DFA 检查" in p.stdout or '"ok": true' in p.stdout

    p2 = subprocess.run([sys.executable, "-m", "wishboard", "lceda", "layout-check", "--pcb", str(bad)],
                        capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), env=env, timeout=60)
    assert p2.returncode == 1
    assert "connector_not_on_edge" in p2.stdout or "USB-C" in p2.stdout