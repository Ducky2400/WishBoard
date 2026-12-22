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
         attr_positions={"Designator": {"x": 283, "y": 612}, "Name": {"x": 245, "y": 400}},
         pcb=dict(x=280, y=-165, rotation=180)),
    dict(key="R1", supplier="C23186", lib="0603WAF5101T5E",
         role="CC1 5.1k 下拉（0603）",
         sch=dict(x=120, y=545, rotation=0),
         pcb=dict(x=320, y=-390, rotation=90)),
    dict(key="R2", supplier="C23186", lib="0603WAF5101T5E",
         role="CC2 5.1k 下拉（0603）",
         sch=dict(x=120, y=485, rotation=0),
         attr_positions={"Designator": {"x": 120, "y": 503}, "Name": {"x": 85, "y": 460}},
         pcb=dict(x=236, y=-390, rotation=90)),
    dict(key="C1", supplier="C15850", lib="CL21A106KAYNNNE_C15850",
         role="VBUS 输入滤波 10uF 0805",
         sch=dict(x=465, y=560, rotation=270),
         pcb=dict(x=500, y=-460, rotation=270)),
    dict(key="C2", supplier="C86004", lib="GRM188R11C104KA01D",
         role="VBUS 输入高频滤波 100nF 0603",
         sch=dict(x=525, y=560, rotation=270),
         pcb=dict(x=590, y=-460, rotation=270)),
    dict(key="U1", supplier="C5446", lib="XC6206P332MR-G_C5446",
         role="3.3V LDO 200mA（SOT-23-3）",
         sch=dict(x=645, y=560, rotation=0),
         attr_positions={"Name": {"x": 645, "y": 508}},
         pcb=dict(x=716, y=-460, rotation=0)),
    dict(key="C3", supplier="C15850", lib="CL21A106KAYNNNE_C15850",
         role="3.3V 输出滤波 10uF 0805",
         sch=dict(x=745, y=560, rotation=270),
         pcb=dict(x=932, y=-460, rotation=270)),
    dict(key="C4", supplier="C86004", lib="GRM188R11C104KA01D",
         role="3.3V 输出高频滤波 100nF 0603",
         sch=dict(x=805, y=560, rotation=270),
         pcb=dict(x=840, y=-460, rotation=270)),
    dict(key="R3", supplier="C21190", lib="0603WAF1001T5E",
         role="LED 限流 1k 0603",
         sch=dict(x=980, y=660, rotation=0),
         pcb=dict(x=1055, y=-460, rotation=0)),
    dict(key="D1", supplier="C2286", lib="KT-0603R",
         role="红色 LED 0603（A→K）",
         sch=dict(x=1050, y=660, rotation=180),
         attr_positions={"Designator": {"x": 1050, "y": 685}, "Name": {"x": 1050, "y": 615}},
         pcb=dict(x=1210, y=-460, rotation=180)),
    dict(key="R4", supplier="C25804", lib="0603WAF1002T5E",
         role="按键上拉 10k 0603",
         sch=dict(x=950, y=520, rotation=270),
         pcb=dict(x=1060, y=-620, rotation=0)),
    dict(key="SW1", supplier="C10850", lib="6x6x7塑料头轻触开关",
         role="6x6 轻触按键（1/4 对角使用）",
         sch=dict(x=940, y=450, rotation=270),
         attr_positions={"Designator": {"x": 920, "y": 495}, "Name": {"x": 970, "y": 380}},
         pcb=dict(x=1060, y=-800, rotation=0)),
    dict(key="J2", supplier="C124376", lib="B-2100S03P-A110",
         role="1x3P 2.54mm 排针：3V3 / GND / BTN",
         sch=dict(x=1070, y=470, rotation=0),
         attr_positions={"Designator": {"x": 1075, "y": 495}, "Name": {"x": 1040, "y": 405}},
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
# J1 rot0 anchor (285,520): signal pins x=250, y=465..575; EH pins x=320, y=465..495
# R1/R2 rot0 anchor x=120: pin1 x=100, pin2 x=140, y=545/485
# C1/C2/C3/C4 rot270 anchors x=465/525/745/805: pin1 top y=580, pin2 bottom y=540
# U1 rot0 anchor (645,560): pin3 VIN (605,560), pin2 VOUT (685,580), pin1 GND (685,540)
# R3 rot0 anchor (980,660): pin1 (960,660), pin2 (1000,660)
# D1 rot180 anchor (1050,660): pin1 A (1030,660), pin2 K (1070,660)
# R4 rot270 anchor (950,520): pin1 top (950,540), pin2 bottom (950,500)
# SW1 rot270 anchor (940,450): pin1 (950,470), pin2 (950,430), pin3 (930,470), pin4 (930,430)
# J2 rot0 anchor (1070,470): pin1 (1050,480), pin2 (1050,470), pin3 (1050,460)
# PCB: J1 anchor (280,-165) rotation=180 => 开口朝板上边/板外，焊盘行朝板内 y=-262.4，
#      外壳槽孔 y=-67.6/-232.2。R1/R2 按真实 CC 引脚对位放在 y=-390：R1(CC1) 在 x=320
#      对准 J1-A5(329.21)，R2(CC2) 在 x=236 对准 J1-B5(211.1)；不再交叉换层，也不贴近
#      两侧 VBUS 焊盘(185.5 / 374.49) 的 24mil 主干通道（R2 左缘 210 距左主干 12.5mil，
#      R1 右缘 346 距右主干 16.5mil，R1/R2 外廓间距 32mil）。
#      主电源/LED 链拉成一条水平中轴 y=-460（中心线对齐，去掉旧版 490/400/300 的上下错层）：
#      C1(10uF,x500) → C2(100nF,x590) → U1(x716, VIN/VOUT 同轴) → C4(100nF,x840) → C3(10uF,x932)
#      → R3(x1055) → D1(x1210)；相邻外廓间隙 26–43mil，其中 C2-U1 42.9mil、U1-C4 40.9mil（≈1mm 返修通道）。
#      按键模块以 x=1060 为轴：R4(1060,-620) 在 SW1(1060,-800) 正上方，36mil 间隙，视觉与受力居中。
#      封装外廓（本体）在 rot180 后 world y 范围约 -253.8..+35.55mil（前端探出 0 边约 35.55mil）；
#      板框上边向上扩到 y=+50，把 USB-C 本体完整包在板框内，前端距板边约 14.45mil，避免“出板”。
#      板框采用按内容收紧的圆角矩形（x30..1485、y+50..-990，1455×1040mil≈37.0×26.4mm，四角 r=50mil）：
#      - 上边 y=+50 包住 USB-C 前端（14.45mil）；左边距 J1 外廓 56.1mil，右边距 J2 外廓 45mil；
#      - 下边距 SW1 外廓 71.9mil（1.83mm），R4 到板边充裕；
#      - 左下留白区放板名/功能说明（中心 x=360），与右下按键形成对角平衡；
#      - 2×M2 非金属化安装孔（孔径 2.2mm=87mil）在底部左右 (110,-890)/(1360,-890)，避让按键、标题与圆角；
#      - 所有铜皮/走线/器件与板边保留 ≥0.4mm（J1 前端按贴边连接器结构预留），四角弧线不切器件/丝印。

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
    # J1 顶部/底部 GND 引脚：短横线接就地 GND 符号
    {"points": [[250, 575], [190, 575]]},
    {"points": [[250, 465], [190, 465]]},
    # J1 VBUS：左接 5V 符号
    {"points": [[250, 565], [150, 565]]},
    {"points": [[250, 475], [150, 475]]},
    # CC2: J1-B5 -> R2 pin2；R2 pin1 -> 左侧 GND
    {"net": "USB_CC2", "points": [[250, 485], [140, 485]]},
    {"points": [[100, 485], [70, 485]]},
    # CC1: J1-A5 -> R1 pin2；R1 pin1 -> 左侧 GND
    {"net": "USB_CC1", "points": [[250, 545], [140, 545]]},
    {"points": [[100, 545], [70, 545]]},
    # 输入滤波 C1/C2
    {"points": [[465, 580], [465, 610]]},
    {"points": [[465, 540], [465, 510]]},
    {"points": [[525, 580], [525, 610]]},
    {"points": [[525, 540], [525, 510]]},
    # LDO U1（Vin pin3 左，Vout pin2 右上，GND pin1 右下）
    {"points": [[605, 560], [570, 560]]},
    {"points": [[685, 580], [720, 580]]},
    {"points": [[685, 540], [720, 540]]},
    # 输出滤波 C3/C4
    {"points": [[745, 580], [745, 610]]},
    {"points": [[745, 540], [745, 510]]},
    {"points": [[805, 580], [805, 610]]},
    {"points": [[805, 540], [805, 510]]},
    # LED 支路
    {"points": [[960, 660], [930, 660]]},
    {"net": "LED_A", "points": [[1000, 660], [1030, 660]]},
    {"points": [[1070, 660], [1110, 660]]},
    # 按键支路：R4 pin1 -> 3V3；R4 pin2 -> SW1-1 -> J2-3 (BTN)
    {"points": [[950, 540], [950, 575]]},
    {"points": [[930, 430], [920, 430], [920, 405]]},
    # J1 外壳/EH 引脚 1..4 接 GND
    {"net": "GND", "points": [[320, 495], [320, 485], [320, 475], [320, 465], [320, 430]]},
    # J2 排针
    {"points": [[1050, 480], [1050, 510]]},
    {"points": [[1050, 470], [1020, 470]]},
    {"net": "BTN", "points": [[950, 500], [950, 470], [975, 470], [975, 460], [1050, 460]]},
]

power_flags = [
    # J1
    {"kind": "ground", "net": "GND", "x": 190, "y": 575, "rotation": 180},
    {"kind": "ground", "net": "GND", "x": 190, "y": 465, "rotation": 0},
    {"kind": "power", "net": "VBUS_5V", "x": 150, "y": 565, "rotation": 0},
    {"kind": "power", "net": "VBUS_5V", "x": 150, "y": 475, "rotation": 180},
    {"kind": "ground", "net": "GND", "x": 320, "y": 430, "rotation": 0},
    # CC 下拉
    {"kind": "ground", "net": "GND", "x": 70, "y": 485, "rotation": 180},
    {"kind": "ground", "net": "GND", "x": 70, "y": 545, "rotation": 180},
    # 输入滤波
    {"kind": "power", "net": "VBUS_5V", "x": 465, "y": 610, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 465, "y": 510, "rotation": 0},
    {"kind": "power", "net": "VBUS_5V", "x": 525, "y": 610, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 525, "y": 510, "rotation": 0},
    # LDO
    {"kind": "power", "net": "VBUS_5V", "x": 570, "y": 560, "rotation": 0},
    {"kind": "power", "net": "VOUT_3V3", "x": 720, "y": 580, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 720, "y": 540, "rotation": 0},
    # 输出滤波
    {"kind": "power", "net": "VOUT_3V3", "x": 745, "y": 610, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 745, "y": 510, "rotation": 0},
    {"kind": "power", "net": "VOUT_3V3", "x": 805, "y": 610, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 805, "y": 510, "rotation": 0},
    # LED
    {"kind": "power", "net": "VOUT_3V3", "x": 930, "y": 660, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 1110, "y": 660, "rotation": 0},
    # 按键
    {"kind": "power", "net": "VOUT_3V3", "x": 950, "y": 575, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 920, "y": 405, "rotation": 0},
    # 排针
    {"kind": "power", "net": "VOUT_3V3", "x": 1050, "y": 510, "rotation": 0},
    {"kind": "ground", "net": "GND", "x": 1020, "y": 470, "rotation": 180},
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
        "outline_mil": {"x": 30, "y": 50, "width": 1455, "height": 1040, "radius": 50, "line_width": 10},
        # Bottom full GND plane (common 2-layer choice): top stays legible for
        # signal routing/pos inspection; top SMD GND pads get short stubs + vias
        # into this plane during post-route polish.  Keep top copper free.
        "copper_pours": [
            {"net": "GND", "layer": 2, "inset": 10, "fill": "solid", "name": "GND_BOTTOM", "priority": 0},
        ],
        "mounting_holes": [
            {"x": 110, "y": -890, "diameter": 87, "plated": False},
            {"x": 1360, "y": -890, "diameter": 87, "plated": False},
        ],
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
        "blocks": [
            {"x": 30, "y": 330, "width": 370, "height": 420,
             "title": "USB-C 5V 输入与 CC 识别", "title_x": 45, "title_y": 734, "title_size": 22},
            {"x": 415, "y": 330, "width": 465, "height": 420,
             "title": "3.3V LDO 稳压与输出滤波", "title_x": 430, "title_y": 734, "title_size": 22},
            {"x": 895, "y": 330, "width": 245, "height": 420,
             "title": "指示灯 / 按键 / 排针", "title_x": 910, "title_y": 734, "title_size": 22},
        ],
        "texts": [
            {"text": "仅受电，无 D+/D-；CC1/CC2 各 5.1kΩ", "x": 45, "y": 692},
            {"text": "XC6206P332MR-G：3.3V / 200mA；10µF + 100nF", "x": 430, "y": 692},
        ],
        "no_connects": no_connects,
        "wires": wires,
        "power_flags": power_flags,
    },
}

out = HERE / "board_ir.json"
out.write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote", out)