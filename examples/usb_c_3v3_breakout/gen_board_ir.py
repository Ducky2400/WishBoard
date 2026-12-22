"""Generate the second validation board IR (USB-C 5V -> 3.3V LDO -> LED / button / 3P header).

Authoring aid only; the checked-in artifact is board_ir.json.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

comp_specs = [
    dict(key="J1", supplier="C165948", lib="TYPE-C-31-M-12",
         role="USB-C 16P 5V 输入（CC 5.1k 受电识别）",
         sch=dict(x=285, y=520, rotation=0),
         attr_positions={"Designator": {"x": 283, "y": 612}, "Name": {"x": 283, "y": 432}},
         pcb=dict(x=280, y=-165, rotation=0)),
    dict(key="R1", supplier="C23186", lib="0603WAF5101T5E",
         role="CC1 5.1k 下拉（0603）",
         sch=dict(x=135, y=545, rotation=0),
         pcb=dict(x=231, y=-430, rotation=90)),
    dict(key="R2", supplier="C23186", lib="0603WAF5101T5E",
         role="CC2 5.1k 下拉（0603）",
         sch=dict(x=135, y=485, rotation=0),
         attr_positions={"Designator": {"x": 135, "y": 503}, "Name": {"x": 100, "y": 460}},
         pcb=dict(x=349, y=-430, rotation=90)),
    dict(key="C1", supplier="C15850", lib="CL21A106KAYNNNE_C15850",
         role="VBUS 输入滤波 10uF 0805",
         sch=dict(x=360, y=560, rotation=270),
         pcb=dict(x=580, y=-490, rotation=270)),
    dict(key="C2", supplier="C86004", lib="GRM188R11C104KA01D",
         role="VBUS 输入高频滤波 100nF 0603",
         sch=dict(x=425, y=560, rotation=270),
         pcb=dict(x=670, y=-490, rotation=270)),
    dict(key="U1", supplier="C5446", lib="XC6206P332MR-G_C5446",
         role="3.3V LDO 200mA（SOT-23-3）",
         sch=dict(x=560, y=560, rotation=0),
         attr_positions={"Name": {"x": 560, "y": 508}},
         pcb=dict(x=700, y=-400, rotation=0)),
    dict(key="C3", supplier="C15850", lib="CL21A106KAYNNNE_C15850",
         role="3.3V 输出滤波 10uF 0805",
         sch=dict(x=700, y=560, rotation=270),
         pcb=dict(x=850, y=-490, rotation=270)),
    dict(key="C4", supplier="C86004", lib="GRM188R11C104KA01D",
         role="3.3V 输出高频滤波 100nF 0603",
         sch=dict(x=765, y=560, rotation=270),
         pcb=dict(x=940, y=-490, rotation=270)),
    dict(key="R3", supplier="C21190", lib="0603WAF1001T5E",
         role="LED 限流 1k 0603",
         sch=dict(x=890, y=660, rotation=0),
         pcb=dict(x=1000, y=-300, rotation=0)),
    dict(key="D1", supplier="C2286", lib="KT-0603R",
         role="红色 LED 0603（A→K）",
         sch=dict(x=970, y=660, rotation=180),
         attr_positions={"Designator": {"x": 970, "y": 685}, "Name": {"x": 965, "y": 615}},
         pcb=dict(x=1115, y=-300, rotation=180)),
    dict(key="R4", supplier="C25804", lib="0603WAF1002T5E",
         role="按键上拉 10k 0603",
         sch=dict(x=920, y=520, rotation=270),
         pcb=dict(x=930, y=-625, rotation=270)),
    dict(key="SW1", supplier="C10850", lib="6x6x7塑料头轻触开关",
         role="6x6 轻触按键（1/4 对角使用）",
         sch=dict(x=910, y=450, rotation=270),
         attr_positions={"Designator": {"x": 850, "y": 460}, "Name": {"x": 805, "y": 350}},
         pcb=dict(x=1060, y=-800, rotation=0)),
    dict(key="J2", supplier="C124376", lib="B-2100S03P-A110",
         role="1x3P 2.54mm 排针：3V3 / GND / BTN",
         sch=dict(x=1020, y=450, rotation=0),
         attr_positions={"Designator": {"x": 1025, "y": 475}, "Name": {"x": 990, "y": 390}},
         pcb=dict(x=1290, y=-100, rotation=0)),
]

components = []
for c in comp_specs:
    item = {
        "key": c["key"],
        "designator": c["key"],
        "role": c["role"],
        "supplier_part": c["supplier"],
        "library_name": c["lib"],
        "schematic": c["sch"],
        "placement": c["pcb"],
    }
    if c.get("attr_positions"):
        item["attr_positions"] = c["attr_positions"]
    components.append(item)

# Component pin geometry (EDA schematic units)
# J1 rot0 anchor (260,520): signal pins x=225, y=465..575; EH pins x=295, y=465..495
# R1/R2 rot0 anchor x=135: pin1 x=115, pin2 x=155, y=545/485
# C1/C2/C3/C4 rot270: pin1 top y=580, pin2 bottom y=540
# U1 rot0 anchor (560,560): pin3 VIN (520,560), pin2 VOUT (600,580), pin1 GND (600,540)
# R3 rot0 anchor (890,660): pin1 (870,660), pin2 (910,660)
# D1 rot180 anchor (970,660): pin1 A (950,660), pin2 K (990,660)
# R4 rot270 anchor (920,520): pin1 top (920,540), pin2 bottom (920,500)
# SW1 rot270 anchor (910,450): pin1 (920,470), pin2 (920,430), pin3 (900,470), pin4 (900,430)
# J2 rot0 anchor (1020,450): pin1 (1000,460), pin2 (1000,450), pin3 (1000,440)

nets = {
    "VBUS_5V": ["J1-A4B9", "J1-B4A9", "C1-1", "C2-1", "U1-3"],
    "GND": [
        "J1-A1B12", "J1-B1A12", "J1-1", "J1-2", "J1-3", "J1-4", "R1-1", "R2-1",
        "C1-2", "C2-2", "U1-1", "C3-2", "C4-2",
        "D1-2", "SW1-4", "J2-2",
    ],
    "VOUT_3V3": ["U1-2", "C3-1", "C4-1", "R3-1", "R4-1", "J2-1"],
    "USB_CC1": ["J1-A5", "R1-2"],
    "USB_CC2": ["J1-B5", "R2-2"],
    "LED_A": ["R3-2", "D1-1"],
    "BTN": ["R4-2", "SW1-1", "J2-3"],
}

wires = [
    # J1 top/bottom GND pins: short horizontal stubs to flags
    {"points": [[250, 575], [190, 575]]},
    {"points": [[250, 465], [190, 465]]},
    # J1 VBUS pins: top left to 5V, bottom left to downward-pointing 5V symbol
    {"points": [[250, 565], [150, 565]]},
    {"points": [[250, 475], [150, 475]]},
    # CC2: J1-B5 -> R2 pin2; R2 pin1 -> upward GND symbol
    {"net": "USB_CC2", "points": [[250, 485], [155, 485]]},
    {"points": [[115, 485], [85, 485]]},
    # CC1: J1-A5 -> R1 pin2; R1 pin1 -> upward GND symbol
    {"net": "USB_CC1", "points": [[250, 545], [155, 545]]},
    {"points": [[115, 545], [85, 545]]},
    # Input caps
    {"points": [[360, 580], [360, 610]]},
    {"points": [[360, 540], [360, 510]]},
    {"points": [[425, 580], [425, 610]]},
    {"points": [[425, 540], [425, 510]]},
    # LDO
    {"points": [[520, 560], [485, 560]]},
    {"points": [[600, 580], [635, 580]]},
    {"points": [[600, 540], [635, 540]]},
    # Output caps
    {"points": [[700, 580], [700, 610]]},
    {"points": [[700, 540], [700, 510]]},
    {"points": [[765, 580], [765, 610]]},
    {"points": [[765, 540], [765, 510]]},
    # LED branch
    {"points": [[840, 660], [870, 660]]},
    {"net": "LED_A", "points": [[910, 660], [950, 660]]},
    {"points": [[990, 660], [1030, 660]]},
    # Button branch: R4 pin1 -> 3V3; R4 pin2 -> SW1-1 -> J2-3 in one wired net
    {"points": [[920, 540], [920, 575]]},
    # SW1-4 GND hook
    {"points": [[900, 430], [870, 430], [870, 405]]},
    # J1 shield pins (1..4) tied to GND
    {"net": "GND", "points": [[320, 495], [320, 485], [320, 475], [320, 465], [320, 430]]},
    # J2 header
    {"points": [[1000, 460], [1000, 485]]},
    {"points": [[1000, 450], [960, 450]]},
    {"net": "BTN", "points": [[920, 500], [920, 470], [940, 470], [940, 440], [1000, 440]]},
]

power_flags = [
    # J1
    {"kind": "ground", "net": "GND", "x": 190, "y": 575, "rotation": 180},
    {"kind": "ground", "net": "GND", "x": 190, "y": 465, "rotation": 0},
    {"kind": "power", "net": "VBUS_5V", "x": 150, "y": 565, "rotation": 0},
    {"kind": "power", "net": "VBUS_5V", "x": 150, "y": 475, "rotation": 180},
    {"kind": "ground", "net": "GND", "x": 320, "y": 430, "rotation": 0},
    # CC resistors
    {"kind": "ground", "net": "GND", "x": 85, "y": 485, "rotation": 180},
    {"kind": "ground", "net": "GND", "x": 85, "y": 545, "rotation": 180},
    # input caps
    {"kind": "power", "net": "VBUS_5V", "x": 360, "y": 610, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 360, "y": 510, "rotation": 0},
    {"kind": "power", "net": "VBUS_5V", "x": 425, "y": 610, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 425, "y": 510, "rotation": 0},
    # LDO
    {"kind": "power", "net": "VBUS_5V", "x": 485, "y": 560, "rotation": 0},
    {"kind": "power", "net": "VOUT_3V3", "x": 635, "y": 580, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 635, "y": 540, "rotation": 0},
    # output caps
    {"kind": "power", "net": "VOUT_3V3", "x": 700, "y": 610, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 700, "y": 510, "rotation": 0},
    {"kind": "power", "net": "VOUT_3V3", "x": 765, "y": 610, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 765, "y": 510, "rotation": 0},
    # LED branch
    {"kind": "power", "net": "VOUT_3V3", "x": 840, "y": 660, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 1030, "y": 660, "rotation": 0},
    # Button
    {"kind": "power", "net": "VOUT_3V3", "x": 920, "y": 575, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 870, "y": 405, "rotation": 0},
    # Header
    {"kind": "power", "net": "VOUT_3V3", "x": 1000, "y": 485, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 960, "y": 450, "rotation": 180},
]

no_connects = [
    "J1-B8", "J1-B7", "J1-A6", "J1-A7", "J1-B6", "J1-A8",
    "SW1-2", "SW1-3",
]

ir = {
    "version": 1,
    "id": "usb_c_3v3_breakout",
    "title": "USB-C 5V 转 3.3V 小系统验证板",
    "description": "USB-C 16P 5V 输入（CC 5.1k×2 受电识别）→ XC6206 3.3V LDO → 3.3V 指示灯、按键上拉与 1x3P 测试排针；含多电源域、显式 NC 与自动布线验证。",
    "board": {
        "name": "Board1",
        "outline_mil": {"x": 0, "y": 0, "width": 1500, "height": 1000, "line_width": 10},
    },
    "components": components,
    "nets": nets,
    "schematic": {
        "sheet": {
            "drawing_symbol": "Drawing-Symbol_A4",
            "show_title_block": True,
            "title_block": {
                "Size": {"showTitle": False, "showValue": False, "value": "A4"},
                "Page Size": {"showTitle": False, "showValue": False, "value": "A4"},
                "Version": {"showTitle": False, "showValue": False, "value": "V1.0"},
            },
        },
        "blocks": [],
        "texts": [
            {"text": "USB-C 5V 输入", "x": 235, "y": 660},
            {"text": "CC 5.1k×2", "x": 45, "y": 605},
            {"text": "输入滤波 10uF + 100nF", "x": 310, "y": 670},
            {"text": "3.3V LDO（XC6206，200mA）", "x": 460, "y": 675},
            {"text": "输出滤波 10uF + 100nF", "x": 650, "y": 670},
            {"text": "3.3V 指示灯（1kΩ 限流）", "x": 830, "y": 715},
            {"text": "按键上拉", "x": 805, "y": 595},
            {"text": "轻触开关", "x": 805, "y": 575},
            {"text": "3P 排针 3V3/GND/BTN", "x": 960, "y": 350},
        ],
        "no_connects": no_connects,
        "wires": wires,
        "power_flags": power_flags,
    },
}

out = HERE / "board_ir.json"
out.write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote", out)