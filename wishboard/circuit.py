"""最小电路 IR（结构化中间表示）与校验。

IR 描述“要画什么、怎么连、怎么摆”，不绑定任何 JS 片段，方便：

- 作为模型/人可检查的计划产物（写入 `artifacts/circuit_ir.json`）；
- 由写入器转换成原理图 Source 写入与 PCB 导入/布局调用；
- 写后用“期望网络表”与真实网表/ERC 自动对账，发现模型或接线错误。

v0 只内置一个实测通过的最小电路（blinky：2P 排针 + 去耦电容 + 限流电阻 + LED），
但结构已为后续功能积木/布局积木留出扩展位。
"""

from __future__ import annotations

from typing import Any

IR_VERSION = 1


class CircuitError(ValueError):
    """电路 IR 结构或连接声明不合法。"""


def minimal_blinky_ir() -> dict[str, Any]:
    """返回最小 LED 指示电路 IR（与实测 4.1.128 写入坐标一致）。

    电路：J1（VCC/GND 2P 排针）→ C1 100nF 去耦；VCC → R1 1kΩ → D1 红色 LED → GND。
    坐标单位：原理图为 EDA 图页单位；PCB 为 mil（1mm = 39.3701mil）。
    """
    return {
        "version": IR_VERSION,
        "id": "minimal_blinky",
        "title": "最小 LED 指示灯电路",
        "description": "2P 2.54mm 排针输入 5V，经 100nF 去耦与 1kΩ 限流电阻点亮 0603 红色 LED。",
        "board": {
            "name": "Board1",
            "outline_mil": {"x": 0, "y": -100, "width": 800, "height": 400, "line_width": 10},
        },
        "components": [
            {
                "key": "J1",
                "designator": "J1",
                "role": "VCC/GND 电源输入排针",
                "supplier_part": "C124375",
                "library_name": "HDR-M_2.54_1x2P",
                "schematic": {"x": 100, "y": 300, "rotation": 0},
                "placement": {"x": 130, "y": -300, "rotation": 90},
            },
            {
                "key": "C1",
                "designator": "C1",
                "role": "VCC 去耦电容 100nF 0603",
                "supplier_part": "C14663",
                "library_name": "CC0603KRX7R9BB104",
                "schematic": {"x": 280, "y": 260, "rotation": 0},
                "placement": {"x": 280, "y": -300, "rotation": 0},
            },
            {
                "key": "R1",
                "designator": "R1",
                "role": "LED 限流电阻 1kΩ 0603",
                "supplier_part": "C21190",
                "library_name": "0603WAF1001T5E",
                "schematic": {"x": 280, "y": 340, "rotation": 0},
                "placement": {"x": 460, "y": -300, "rotation": 0},
            },
            {
                "key": "D1",
                "designator": "D1",
                "role": "红色 LED 0603（A→K）",
                "supplier_part": "C2286",
                "library_name": "KT-0603R",
                "schematic": {"x": 360, "y": 340, "rotation": 180},
                "placement": {"x": 630, "y": -300, "rotation": 180},
            },
        ],
        # 期望网络表：左侧网络名，右侧为“位号-引脚号”。写后与 ERC/PCB 网表逐项对账。
        "nets": {
            "VCC": ["J1-1", "C1-1", "R1-1"],
            "GND": ["J1-2", "C1-2", "D1-2"],
            "LED_A": ["R1-2", "D1-1"],
        },
        "schematic": {
            # Source API 实测：分段导线必须显式写同一 net 才会并网；每段都是一次 Wire.add。
            "wires": [
                {"net": "VCC", "points": [[180, 380], [180, 340], [180, 260]]},
                {"net": "VCC", "points": [[180, 340], [260, 340]]},
                {"net": "VCC", "points": [[180, 260], [260, 260]]},
                # J1 用短引线 + 独立电源符号接到 VCC/GND，避免长导线穿过器件符号
                {"net": "VCC", "points": [[40, 305], [80, 305]]},
                {"net": "LED_A", "points": [[300, 340], [340, 340]]},
                {"net": "GND", "points": [[380, 340], [380, 220]]},
                {"net": "GND", "points": [[380, 220], [300, 220], [140, 220]]},
                {"net": "GND", "points": [[300, 220], [300, 260]]},
                {"net": "GND", "points": [[40, 295], [80, 295]]},
            ],
            "power_flags": [
                {"kind": "power", "net": "VCC", "x": 180, "y": 380, "rotation": 0},
                {"kind": "ground", "net": "GND", "x": 140, "y": 220, "rotation": 0},
                {"kind": "power", "net": "VCC", "x": 40, "y": 305, "rotation": 0},
                {"kind": "ground", "net": "GND", "x": 40, "y": 295, "rotation": 0},
            ],
        },
    }


def _pin_ref_ok(ref: str) -> bool:
    return isinstance(ref, str) and "-" in ref and all(p.strip() for p in ref.split("-", 1))


def validate_ir(ir: dict[str, Any]) -> list[str]:
    """校验 IR 结构、接线网格、板框与布局范围；返回错误信息列表（空表示通过）。"""
    errors: list[str] = []
    if not isinstance(ir, dict):
        return ["IR 必须是 JSON 对象"]
    if ir.get("version") != IR_VERSION:
        errors.append(f"IR version 必须为 {IR_VERSION}")
    comps = ir.get("components")
    if not isinstance(comps, list) or not comps:
        return errors + ["components 必须是非空数组"]
    designators: set[str] = set()
    for i, c in enumerate(comps):
        if not isinstance(c, dict):
            errors.append(f"components[{i}] 不是对象")
            continue
        des = c.get("designator")
        if not des or not isinstance(des, str):
            errors.append(f"components[{i}] 缺少 designator")
        elif des in designators:
            errors.append(f"designator 重复：{des}")
        else:
            designators.add(des)
        for key in ("supplier_part", "library_name"):
            if not isinstance(c.get(key), str) or not c.get(key, "").strip():
                errors.append(f"{des or i}: 缺少 {key}")
        for key in ("schematic", "placement"):
            pos = c.get(key)
            if not isinstance(pos, dict) or not all(isinstance(pos.get(a), (int, float)) for a in ("x", "y")):
                errors.append(f"{des or i}: {key} 需要数值 x/y")
        if isinstance(c.get("properties"), dict):
            bad = {"Symbol", "SymbolName", "Device", "DeviceName", "Devices", "Footprint", "FootprintName", "Footprints", "Unique ID"} & set(c["properties"])
            if bad:
                errors.append(f"{des or i}: properties 含保留键 {sorted(bad)}")

    nets = ir.get("nets")
    declared_nets: set[str] = set()
    if not isinstance(nets, dict) or not nets:
        errors.append("nets 必须是非空对象（网络名 → 引脚列表）")
    else:
        for name, refs in nets.items():
            if not isinstance(name, str) or not name.strip():
                errors.append("网络名不能为空")
                continue
            declared_nets.add(name)
            if not isinstance(refs, list) or len(refs) < 2:
                errors.append(f"网络 {name} 至少需要 2 个引脚")
                continue
            for ref in refs:
                if not _pin_ref_ok(ref):
                    errors.append(f"网络 {name} 的引脚写法非法：{ref!r}（应为 位号-引脚号）")
                    continue
                des = ref.split("-", 1)[0]
                if designators and des not in designators:
                    errors.append(f"网络 {name} 引用了不存在的器件：{des}")

    outline = (ir.get("board") or {}).get("outline_mil")
    box = None
    if not isinstance(outline, dict) or not all(isinstance(outline.get(k), (int, float)) for k in ("x", "y", "width", "height")):
        errors.append("board.outline_mil 需要数值 x/y/width/height")
    elif outline["width"] <= 0 or outline["height"] <= 0:
        errors.append("board.outline_mil 的宽高必须大于 0")
    else:
        # 板坐标 Y 向上为正；矩形 (x,y) 是左上角，向下延伸 height（即 y-height .. y）
        box = (outline["x"], outline["y"] - outline["height"], outline["x"] + outline["width"], outline["y"])
        for c in comps:
            if not isinstance(c, dict) or not isinstance(c.get("placement"), dict):
                continue
            p = c["placement"]
            px, py = p.get("x"), p.get("y")
            if isinstance(px, (int, float)) and isinstance(py, (int, float)):
                if not (box[0] <= px <= box[2] and box[1] <= py <= box[3]):
                    errors.append(f"{c.get('designator')}: 布局坐标 ({px},{py}) 不在板框内 {box}")

    sch = ir.get("schematic")
    if not isinstance(sch, dict):
        errors.append("schematic 必须是对象")
    else:
        wires = sch.get("wires")
        if not isinstance(wires, list) or not wires:
            errors.append("schematic.wires 必须是非空数组")
        else:
            for i, w in enumerate(wires):
                if not isinstance(w, dict):
                    errors.append(f"wires[{i}] 不是对象")
                    continue
                net = w.get("net")
                if net not in declared_nets:
                    errors.append(f"wires[{i}] 使用了未声明网络：{net!r}")
                pts = w.get("points")
                if not isinstance(pts, list) or len(pts) < 2 or any(
                    not (isinstance(pt, list) and len(pt) == 2 and all(isinstance(v, (int, float)) for v in pt))
                    for pt in pts
                ):
                    errors.append(f"wires[{i}] points 必须是至少 2 个 [x,y] 数值点")
                    continue
                for a, b in zip(pts, pts[1:]):
                    if a[0] != b[0] and a[1] != b[1]:
                        errors.append(f"wires[{i}] 存在斜线段 {a}→{b}（只允许水平/垂直）")
                    if a == b:
                        errors.append(f"wires[{i}] 存在零长度线段 {a}")
        flags = sch.get("power_flags") or []
        if not isinstance(flags, list):
            errors.append("schematic.power_flags 必须是数组")
        else:
            for i, f in enumerate(flags):
                if not isinstance(f, dict):
                    errors.append(f"power_flags[{i}] 不是对象")
                    continue
                if f.get("kind") not in {"power", "ground"}:
                    errors.append(f"power_flags[{i}] kind 只能是 power/ground")
                if f.get("net") not in declared_nets:
                    errors.append(f"power_flags[{i}] 使用了未声明网络：{f.get('net')!r}")
                if not all(isinstance(f.get(k), (int, float)) for k in ("x", "y")):
                    errors.append(f"power_flags[{i}] 需要数值 x/y")
    return errors


def require_valid(ir: dict[str, Any]) -> dict[str, Any]:
    errors = validate_ir(ir)
    if errors:
        raise CircuitError("电路 IR 校验失败：" + "；".join(errors))
    return ir


def expected_pin_net_map(ir: dict[str, Any]) -> dict[str, str]:
    """把 `{net: [位号-引脚, ...]}` 展开成 `{位号-引脚: net}`，便于与 PCB 焊盘网络逐项核对。"""
    out: dict[str, str] = {}
    for net, refs in (ir.get("nets") or {}).items():
        for ref in refs:
            out[str(ref)] = str(net)
    return out