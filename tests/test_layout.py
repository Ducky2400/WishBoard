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


def _snap(comps, strings=None, outline=None):
    return {
        "path": "synthetic.epcb2",
        "outline": outline or _outline(),
        "components": comps,
        "strings": strings or [],
        "board_holes": [],
    }


def _codes(report):
    return [f["code"] for f in report["findings"]]


def test_good_layout_passes_all_checks():
    snap = _snap([
        _comp("R1", (100, 100, 200, 160)),
        _comp("C1", (240, 100, 320, 160)),
    ], strings=[{
        "text": "R1", "x": 150, "y": 220, "layer": 3,
        "font_size": 20, "stroke_width": 2, "origin": "CENTER_MIDDLE", "angle": 0,
    }])
    r = check_layout(snap)
    assert r["ok"] is True
    assert r["summary"]["status"] == "pass"
    assert [c["status"] for c in r["checks"]] == ["pass"] * 5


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