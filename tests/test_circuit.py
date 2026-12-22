import copy
import json

import pytest

from wishboard.circuit import (
    CircuitError,
    expected_pin_net_map,
    load_ir_file,
    minimal_blinky_ir,
    require_valid,
    validate_ir,
)


def test_load_ir_file_reports_clear_errors(tmp_path):
    good = tmp_path / "board.json"
    good.write_text(json.dumps(minimal_blinky_ir(), ensure_ascii=False), encoding="utf-8")
    loaded = load_ir_file(good)
    assert loaded["id"] == "minimal_blinky"

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(CircuitError, match="不是合法 JSON"):
        load_ir_file(bad_json)

    not_obj = tmp_path / "list.json"
    not_obj.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(CircuitError, match="顶层必须是 JSON 对象"):
        load_ir_file(not_obj)

    with pytest.raises(CircuitError, match="无法读取 IR 文件"):
        load_ir_file(tmp_path / "missing.json")


def test_minimal_blinky_ir_is_valid_and_complete():
    ir = minimal_blinky_ir()
    assert validate_ir(ir) == []
    assert len(ir["components"]) == 4
    assert set(ir["nets"]) == {"VCC", "GND", "LED_A"}
    # 4 个两脚器件 = 8 个引脚，全部应出现在期望网络表中且只出现一次
    refs = [ref for pins in ir["nets"].values() for ref in pins]
    assert len(refs) == len(set(refs)) == 8
    assert {ref.split("-")[0] for ref in refs} == {"J1", "C1", "R1", "D1"}
    # 每段导线都为水平/垂直；显式写的网络名必须在声明网络里（电源符号短导线可不写 net，避免重复标名）
    named_wires = [w for w in ir["schematic"]["wires"] if w.get("net") is not None]
    assert [w["net"] for w in named_wires] == ["LED_A"]
    for wire in ir["schematic"]["wires"]:
        if wire.get("net") is not None:
            assert wire["net"] in ir["nets"]
        for a, b in zip(wire["points"], wire["points"][1:]):
            assert a[0] == b[0] or a[1] == b[1]
    # 电源/地符号按功能块就近放置，全部落在对应网络上
    flags = ir["schematic"]["power_flags"]
    assert {f["net"] for f in flags} == {"VCC", "GND"}
    assert sum(1 for f in flags if f["net"] == "VCC") == 3
    assert sum(1 for f in flags if f["net"] == "GND") == 3
    # 简单测试电路不强制分块：不生成 blocks，但保留 A4 图纸/标题栏与必要说明文字
    sheet = ir["schematic"]["sheet"]
    assert sheet["drawing_symbol"] == "Drawing-Symbol_A4"
    assert sheet["show_title_block"] is True
    assert sheet["title_block"]["Size"]["value"] == "A4"
    assert ir["schematic"]["blocks"] == []
    assert ir["schematic"]["no_connects"] == []
    assert len(ir["schematic"]["texts"]) >= 1
    assert not any(c["designator"] == "J2" for c in ir["components"])
    # 器件名与立创料号对应
    assert {c["supplier_part"] for c in ir["components"]} == {"C124375", "C14663", "C21190", "C2286"}
    # 默认不覆盖库属性（避免 ATTRMATCHCODE 警告）
    assert all("properties" not in c for c in ir["components"])


def test_expected_pin_net_map():
    ir = minimal_blinky_ir()
    pins = expected_pin_net_map(ir)
    assert pins == {
        "J1-1": "VCC", "C1-1": "VCC", "R1-1": "VCC",
        "J1-2": "GND", "C1-2": "GND", "D1-2": "GND",
        "R1-2": "LED_A", "D1-1": "LED_A",
    }


def test_validate_ir_reports_structural_errors():
    ir = minimal_blinky_ir()
    bad = copy.deepcopy(ir)
    bad["components"][1]["designator"] = "J1"
    bad["components"][0]["properties"] = {"Symbol": "x"}
    bad["components"][2]["placement"] = {"x": 999, "y": -300, "rotation": 0}
    bad["schematic"]["wires"].append({"net": "NOPE", "points": [[0, 0], [10, 10]]})
    errs = validate_ir(bad)
    text = "；".join(errs)
    assert "designator 重复" in text
    assert "保留键" in text
    assert "不在板框内" in text
    assert "未声明网络" in text
    assert "斜线段" in text
    with pytest.raises(CircuitError):
        require_valid(bad)


def test_validate_ir_rejects_bad_net_and_outline():
    ir = minimal_blinky_ir()
    ir["nets"]["VCC"] = ["J1-1", "X99-1"]
    ir["nets"]["GND"] = ["J1-2"]
    ir["board"]["outline_mil"]["width"] = 0
    errs = validate_ir(ir)
    joined = "；".join(errs)
    assert "不存在的器件" in joined
    assert "至少需要 2 个引脚" in joined
    assert "宽高必须大于 0" in joined
    assert validate_ir([]) == ["IR 必须是 JSON 对象"]
    assert validate_ir({"version": 1})[0].startswith("components")


def test_validate_ir_supports_polygon_and_rounded_outlines():
    ir = minimal_blinky_ir()
    # 简单凹多边形（世界坐标 Y 向上）；允许把首点重复写在末尾
    ir["board"]["outline_mil"] = {
        "points": [[0, 60], [900, 60], [900, -300], [400, -300], [400, -500], [0, -500], [0, 60]],
        "line_width": 10,
    }
    assert validate_ir(ir) == []

    outside = copy.deepcopy(ir)
    outside["components"][0]["placement"] = {"x": 700, "y": -450, "rotation": 0}
    assert "不在板框内" in "；".join(validate_ir(outside))

    bowtie = copy.deepcopy(ir)
    bowtie["board"]["outline_mil"]["points"] = [[0, 0], [100, 100], [100, 0], [0, 100]]
    assert "不能自相交" in "；".join(validate_ir(bowtie))

    bad_shape = copy.deepcopy(ir)
    bad_shape["board"]["outline_mil"]["points"] = [[0, 0], [10, 10]]
    assert "至少 3 个" in "；".join(validate_ir(bad_shape))

    rounded = minimal_blinky_ir()
    rounded["board"]["outline_mil"] = {"x": 0, "y": 60, "width": 800, "height": 400, "radius": 40}
    assert validate_ir(rounded) == []

    too_round = copy.deepcopy(rounded)
    too_round["board"]["outline_mil"]["radius"] = 300
    assert "不能超过短边的一半" in "；".join(validate_ir(too_round))

    negative = copy.deepcopy(rounded)
    negative["board"]["outline_mil"]["radius"] = -1
    assert "非负数值" in "；".join(validate_ir(negative))


def test_validate_ir_blocks_and_no_connects():
    ir = minimal_blinky_ir()
    # 合法 NC：J1-9 只是结构校验（实际引脚是否存在由驱动写入时回读库器件再拦截）
    ir["schematic"]["no_connects"] = ["J1-9"]
    assert validate_ir(ir) == []

    bad = copy.deepcopy(minimal_blinky_ir())
    bad["schematic"]["blocks"].append({"x": 0, "y": 0, "width": 0, "height": 10, "title": ""})
    bad["schematic"]["blocks"].append({"x": 0, "y": 0, "width": 10, "height": 10, "title_size": 999})
    bad["schematic"]["no_connects"] = ["J1-1", "bad", "X99-1", "J1-9", "J1-9"]
    errs = validate_ir(bad)
    joined = "；".join(errs)
    assert "宽高必须大于 0" in joined
    assert "title 必须是非空字符串" in joined
    assert "title_size 必须在 10–60 之间" in joined
    assert "已接入网络" in joined
    assert "写法非法" in joined
    assert "不存在的器件" in joined
    assert "no_connects 重复" in joined

    dup = copy.deepcopy(minimal_blinky_ir())
    dup["nets"]["LED_A"].append("J1-1")
    assert "同时出现在网络" in "；".join(validate_ir(dup))


def test_driver_schematic_writer_supports_blocks_and_nc():
    from wishboard import driver

    js = driver._JS_BUILD_SCHEMATIC
    assert "sch_SourcePrimitiveRectangle.add" in js
    assert "sch_PrimitiveText.create" in js
    assert "sch_SourcePin.setNoConnect" in js
    assert "noConnects" in js and "blockTitles" in js


def test_validate_ir_copper_pours_and_mounting_holes():
    ir = minimal_blinky_ir()
    ir["board"]["copper_pours"] = [
        {"net": "GND", "layer": 2, "inset": 10, "fill": "solid", "name": "GND_BOTTOM", "priority": 0},
    ]
    ir["board"]["mounting_holes"] = [
        {"x": 700, "y": -200, "diameter": 60, "plated": False},
    ]
    assert validate_ir(ir) == []

    bad = copy.deepcopy(minimal_blinky_ir())
    bad["board"]["copper_pours"] = [
        {"net": "NOPE", "layer": 3, "inset": -1, "fill": "hatch", "priority": "high", "preserve_silos": "yes"},
        "not-a-pour",
    ]
    bad["board"]["mounting_holes"] = [
        {"x": 700, "y": -200, "diameter": 0},
        {"x": 10, "y": -200, "diameter": 60, "plated": "no"},
        "not-a-hole",
    ]
    text = "；".join(validate_ir(bad))
    assert "copper_pours[0] 使用了未声明网络" in text
    assert "layer 只能是 1(顶层) 或 2(底层)" in text
    assert "inset 必须是非负数值" in text
    assert "fill 只能是 solid/45grid/90grid" in text
    assert "priority 必须是数值" in text
    assert "preserve_silos 必须是布尔值" in text
    assert "copper_pours[1] 不是对象" in text
    assert "diameter>0" in text
    assert "plated 必须是布尔值" in text
    assert "超出板框" in text
    assert "mounting_holes[2] 不是对象" in text

    huge = copy.deepcopy(ir)
    huge["board"]["copper_pours"][0]["inset"] = 500
    assert "内缩后板框无面积" in "；".join(validate_ir(huge))


def test_driver_pcb_writer_supports_thermal_pours_and_mounting_holes():
    from wishboard import driver

    js = driver._JS_BUILD_PCB
    assert "pcb_PrimitivePad.create" in js and "mounting_holes" in js
    assert "pcb_PrimitivePour.create" in js and "rebuildAllCopperRegions" in js
    assert "copper_pours" in js


def test_driver_pcb_writer_supports_polygon_and_rounded_outline():
    from wishboard import driver
    from wishboard.circuit import point_in_outline

    js = driver._JS_BUILD_PCB
    assert "polyPoints" in js and "path.push('L')" in js
    assert "typeof o.radius" in js and "['R', o.x, o.y, o.width, o.height, 0, radius]" in js
    # 圆角矩形角落按半径裁圆：角点外拒、直边内收
    rounded = {"x": 0, "y": 100, "width": 400, "height": 200, "radius": 40}
    assert point_in_outline(200, 0, rounded) is True
    assert point_in_outline(5, -95, rounded) is False
    assert point_in_outline(20, -80, rounded) is True