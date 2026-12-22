"""最小电路 IR（结构化中间表示）与校验。

IR 描述“要画什么、怎么连、怎么摆”，不绑定任何 JS 片段，方便：

- 作为模型/人可检查的计划产物（写入 `artifacts/circuit_ir.json`）；
- 由写入器转换成原理图 Source 写入与 PCB 导入/布局调用；
- 写后用“期望网络表”与真实网表/ERC 自动对账，发现模型或接线错误。

v0 只内置一个实测通过的最小电路（blinky：2P 排针 + 去耦电容 + 限流电阻 + LED），
但结构已为后续功能积木/布局积木留出扩展位。
"""

from __future__ import annotations

import json
from pathlib import Path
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
                "schematic": {"x": 260, "y": 480, "rotation": 0},
                "attr_positions": {"Designator": {"x": 260, "y": 520}},
                "placement": {"x": 130, "y": -300, "rotation": 90},
            },
            {
                "key": "C1",
                "designator": "C1",
                "role": "VCC 去耦电容 100nF 0603",
                "supplier_part": "C14663",
                "library_name": "CC0603KRX7R9BB104",
                # 270° 让 C1 竖放：1 脚 VCC 在上、2 脚 GND 在下（符合去耦电容习惯画法）
                "schematic": {"x": 480, "y": 480, "rotation": 270},
                "attr_positions": {"Designator": {"x": 505, "y": 480}},
                "placement": {"x": 280, "y": -300, "rotation": 0},
            },
            {
                "key": "R1",
                "designator": "R1",
                "role": "LED 限流电阻 1kΩ 0603",
                "supplier_part": "C21190",
                "library_name": "0603WAF1001T5E",
                "schematic": {"x": 760, "y": 500, "rotation": 0},
                "attr_positions": {"Designator": {"x": 760, "y": 520}},
                "placement": {"x": 460, "y": -300, "rotation": 0},
            },
            {
                "key": "D1",
                "designator": "D1",
                "role": "红色 LED 0603（A→K）",
                "supplier_part": "C2286",
                "library_name": "KT-0603R",
                "schematic": {"x": 900, "y": 500, "rotation": 180},
                # D1 的 Name（型号）默认位置会压到 LED 符号上，往下挪开；位号保持在上方
                "attr_positions": {"Designator": {"x": 900, "y": 525}, "Name": {"x": 895, "y": 455}},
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
            # 按真实工程师习惯画 A4 图纸：
            # - 每块功能单独成形，用短导线 + 就近 VCC/GND 电源符号，不拉横跨整页的长总线；
            # - VCC/GND 导线不写 net，网络名由电源符号给出，避免每条线上重复显示网络文字；
            # - 只有局部信号网络 LED_A 在导线上标一次网络名；
            # - 每段导线都是一次连续折线：一端接器件引脚，另一端接电源符号锚点/另一引脚。
            "sheet": {
                "drawing_symbol": "Drawing-Symbol_A4",
                "show_title_block": True,
                "title_block": {
                    # Size 是写页幅的专用 key；Version/Page Size 只显示值（标题文字由图框单元格提供），
                    # 不要再给模板没有预置位置的字段（如 Name）赋值，否则会掉到图框外。
                    "Size": {"showTitle": False, "showValue": False, "value": "A4"},
                    "Page Size": {"showTitle": False, "showValue": False, "value": "A4"},
                    "Version": {"showTitle": False, "showValue": False, "value": "V1.0"},
                },
            },
            "blocks": [],
            "texts": [
                # 简单测试电路不画功能块外框/大标题，只保留轻量说明文字，避免空洞和重复分块
                {"text": "5V 电源输入", "x": 196, "y": 590},
                {"text": "VCC 去耦", "x": 456, "y": 590},
                {"text": "100nF", "x": 504, "y": 458},
                {"text": "LED 指示灯（1kΩ 限流）", "x": 696, "y": 575},
            ],
            "no_connects": [],
            "wires": [
                # J1 电源输入块（独立放置）：1 脚 → 上方 VCC 符号；2 脚 → 下方 GND 符号
                {"points": [[240, 485], [200, 485], [200, 540]]},
                {"points": [[240, 475], [200, 475], [200, 420]]},
                # C1 去耦块：竖放，上端 VCC、下端 GND
                {"points": [[480, 500], [480, 540]]},
                {"points": [[480, 460], [480, 420]]},
                # LED 支路：VCC → R1 →（单次标名 LED_A）→ D1 → GND
                {"points": [[740, 500], [700, 500]]},
                {"net": "LED_A", "points": [[780, 500], [880, 500]]},
                {"points": [[920, 500], [960, 500], [960, 450]]},
            ],
            "power_flags": [
                {"kind": "power", "net": "VCC", "x": 200, "y": 540, "rotation": 0},
                {"kind": "ground", "net": "GND", "x": 200, "y": 420, "rotation": 0},
                {"kind": "power", "net": "VCC", "x": 480, "y": 540, "rotation": 0},
                {"kind": "ground", "net": "GND", "x": 480, "y": 420, "rotation": 0},
                {"kind": "power", "net": "VCC", "x": 700, "y": 500, "rotation": 0},
                {"kind": "ground", "net": "GND", "x": 960, "y": 450, "rotation": 0},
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
        ap = c.get("attr_positions")
        if ap is not None:
            if not isinstance(ap, dict):
                errors.append(f"{des or i}: attr_positions 必须是对象")
            else:
                for key, pos in ap.items():
                    if not isinstance(pos, dict) or not all(isinstance(pos.get(a), (int, float)) for a in ("x", "y")):
                        errors.append(f"{des or i}: attr_positions[{key}] 需要数值 x/y")

    nets = ir.get("nets")
    declared_nets: set[str] = set()
    declared_pins: dict[str, str] = {}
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
                    continue
                if ref in declared_pins and declared_pins[ref] != str(name):
                    errors.append(f"引脚 {ref} 同时出现在网络 {declared_pins[ref]} 与 {name}")
                else:
                    declared_pins.setdefault(ref, str(name))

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
                # net 可省略：单段导线直接接引脚↔电源符号/引脚时由网络符号/引脚决定网络，不在导线上重复标名
                if net is not None and net not in declared_nets:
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
        sheet = sch.get("sheet")
        if sheet is not None:
            if not isinstance(sheet, dict):
                errors.append("schematic.sheet 必须是对象")
            elif not isinstance(sheet.get("drawing_symbol"), str) or not sheet.get("drawing_symbol", "").strip():
                errors.append("schematic.sheet.drawing_symbol 必须是非空字符串（如 Drawing-Symbol_A4）")
            tb = sheet.get("title_block")
            if tb is not None:
                if not isinstance(tb, dict):
                    errors.append("schematic.sheet.title_block 必须是对象")
                else:
                    for key, item in tb.items():
                        if not isinstance(item, dict) or not isinstance(item.get("showTitle"), bool) or not isinstance(item.get("showValue"), bool):
                            errors.append(f"title_block[{key}] 需要布尔 showTitle/showValue")
        texts = sch.get("texts")
        if texts is not None:
            if not isinstance(texts, list):
                errors.append("schematic.texts 必须是数组")
            else:
                for i, t in enumerate(texts):
                    if not isinstance(t, dict) or not isinstance(t.get("text"), str) or not t.get("text", "").strip():
                        errors.append(f"texts[{i}] 缺少 text")
                    elif not all(isinstance(t.get(k), (int, float)) for k in ("x", "y")):
                        errors.append(f"texts[{i}] 需要数值 x/y")

        # 功能块图框与标题（参考人画图规范：每块一个框 + 左上角标题）
        blocks = sch.get("blocks")
        if blocks is not None:
            if not isinstance(blocks, list):
                errors.append("schematic.blocks 必须是数组")
            else:
                for i, b in enumerate(blocks):
                    if not isinstance(b, dict):
                        errors.append(f"blocks[{i}] 不是对象")
                        continue
                    if not all(isinstance(b.get(k), (int, float)) for k in ("x", "y", "width", "height")):
                        errors.append(f"blocks[{i}] 需要数值 x/y/width/height")
                    elif b["width"] <= 0 or b["height"] <= 0:
                        errors.append(f"blocks[{i}] 宽高必须大于 0")
                    title = b.get("title")
                    if title is not None and (not isinstance(title, str) or not title.strip()):
                        errors.append(f"blocks[{i}].title 必须是非空字符串")
                    ts = b.get("title_size")
                    if ts is not None and (not isinstance(ts, (int, float)) or not 10 <= ts <= 60):
                        errors.append(f"blocks[{i}].title_size 必须在 10–60 之间")

        # 未用引脚显式 NC：必须是不在已声明网络中的合法“位号-引脚”引用，且不能重复
        nc = sch.get("no_connects")
        if nc is not None:
            if not isinstance(nc, list):
                errors.append("schematic.no_connects 必须是数组")
            else:
                seen_nc: set[str] = set()
                for i, ref in enumerate(nc):
                    if not _pin_ref_ok(ref):
                        errors.append(f"no_connects[{i}] 写法非法：{ref!r}（应为 位号-引脚号）")
                        continue
                    des = ref.split("-", 1)[0]
                    if designators and des not in designators:
                        errors.append(f"no_connects[{i}] 引用了不存在的器件：{des}")
                    if ref in declared_pins:
                        errors.append(f"no_connects[{i}] 引脚 {ref} 已接入网络 {declared_pins[ref]}，不能同时标记 NC")
                    if ref in seen_nc:
                        errors.append(f"no_connects 重复：{ref}")
                    seen_nc.add(ref)
    return errors


def load_ir_file(path: str | Path) -> dict[str, Any]:
    """从 JSON 文件读取外部电路 IR；文件读取失败或 JSON 非法时抛出 CircuitError。"""
    p = Path(path)
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise CircuitError(f"无法读取 IR 文件 {p}：{exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CircuitError(f"IR 文件 {p} 不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise CircuitError(f"IR 文件 {p} 顶层必须是 JSON 对象")
    return data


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