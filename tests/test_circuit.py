import copy

import pytest

from wishboard.circuit import (
    CircuitError,
    expected_pin_net_map,
    minimal_blinky_ir,
    require_valid,
    validate_ir,
)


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
    # 必须配置图纸模板与标题栏，并带功能块注释
    sheet = ir["schematic"]["sheet"]
    assert sheet["drawing_symbol"] == "Drawing-Symbol_A4"
    assert sheet["show_title_block"] is True
    assert sheet["title_block"]["Size"]["value"] == "A4"
    assert len(ir["schematic"]["texts"]) >= 1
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