# usb_c_3v3_breakout：USB-C 5V → 3.3V 小系统验证板

第二块端到端验证板（`examples/usb_c_3v3_breakout/board_ir.json`）：用于验证 **外部 IR**、多电源域（`VBUS_5V` / `VOUT_3V3` / `GND`）、显式 NC、连接器外壳接地、A4 原理图分块布局与观感、连接器朝向、确定性布局与官方自动布线限界。

> 本目录只提交可复用的 IR、生成脚本与后处理脚本；Gerber/BOM/截图等生成物按仓库约定不入库，运行后落在本次 run 的 `artifacts/`。

## 电路与物料

- 电源：USB-C 16P 受电口 `J1`（`C165948`，`TYPE-C-31-M-12`）→ 双 CC 5.1k 下拉识别 → `C1 10uF + C2 100nF` 输入滤波 → `U1 XC6206P332MR-G`（`C5446`，SOT-23-3，200mA 3.3V LDO）→ `C3 10uF + C4 100nF` 输出滤波 → `3V3`。
- 指示/交互：`R3 1k` + `D1` 红色 LED（`KT-0603R`）；`R4 10k` 上拉 + `SW1` 6×6 轻触开关；`J2` 1×3P 2.54mm 排针（`3V3 / GND / BTN`）。
- 板框：1500×1050 mil（上边 `y=+50mil`，下边 `-1000mil`；比初版上扩 50mil 把 USB-C 本体完整包进板框）；13 个器件、7 个网络。
- 原理图：A4 图框 + 标题栏，按功能分 **3 块**（`schematic.blocks`）——① USB-C 5V 输入与 CC 识别（J1/R1/R2）；② 3.3V LDO 稳压与输出滤波（C1/C2/U1/C3/C4）；③ 指示灯 / 按键 / 排针（R3/D1/R4/SW1/J2）。块框包住全部符号、电源符号文字和位号，标题/注释不压线；不再是简单测试板的“不分块自然排布”。
- PCB 朝向与板框包络：`J1` 放在板子上边，`placement.rotation=180`，USB-C 开口朝板上边/板外，焊盘行朝板内（`y≈-262.4mil`），R1/R2 紧邻焊盘行放在 `y=-380mil`；`J2` 在右上边，按键/LED 在板内可操作区。`TYPE-C-31-M-12` 本体外廓在 rot180 后 world y≈`-253.8..+35.55mil`，板框上边定在 `y=+50mil`，前端距板边约 14.45mil，**本体不超出板框**。
- PCB 布局按真实人画法从左到右拉通电源流：`C1 10uF(515)` → `C2 100nF(605)` → `U1(710)` → `C4 100nF(830)` → `C3 10uF(920)` → `R3(990)` + `D1(1135)`；按键区把 `R4` 从 `C4/SW1` 夹缝中移出、水平放在 `SW1` 上方 `(1040,-635)`。全板 13 个器件世界外廓两两零重叠，相邻关键间距：`C1-C2 26.4mil`、`C2-U1 21.9mil`、`U1-C4 36.9mil`、`C4-C3 26.4mil`、`R3-D1 32.6mil`、`R4-SW1 20.9mil`；旧版 `C2/U1` 重叠（x≈53.08、y≈25.20mil）与 `R4/SW1` 2.4mil、`R3/D1` 2.6mil 贴边问题全部消除。
- `J1` 四个外壳/EH 脚（`J1-1..4`）接 `GND`（真实工程规范）；未用的 6 个 USB-C 信号脚与 `SW1-2/3` 共 8 个脚显式标 NC（`no_connects`）。

| 位号 | 立创料号 | 库内名称 | 参数/作用 |
|---|---|---|---|
| J1 | C165948 | TYPE-C-31-M-12 | USB-C 16P 受电 5V |
| R1, R2 | C23186 | 0603WAF5101T5E | CC1/CC2 5.1kΩ 下拉 |
| C1, C3 | C15850 | CL21A106KAYNNNE_C15850 | 10uF 0805 输入/输出滤波 |
| C2, C4 | C86004 | GRM188R11C104KA01D | 100nF 0603 高频滤波 |
| U1 | C5446 | XC6206P332MR-G_C5446 | 3.3V 200mA LDO |
| R3 | C21190 | 0603WAF1001T5E | LED 限流 1kΩ |
| D1 | C2286 | KT-0603R | 红色 LED 0603 |
| R4 | C25804 | 0603WAF1002T5E | 按键上拉 10kΩ |
| SW1 | C10850 | 6x6x7塑料头轻触开关 | 轻触按键（1/4 对角使用） |
| J2 | C124376 | B-2100S03P-A110 | 1×3P 2.54mm 排针 3V3/GND/BTN |

网络：`VBUS_5V`、`GND`、`VOUT_3V3`、`USB_CC1`、`USB_CC2`、`LED_A`、`BTN`。

## 复现

需要已安装并连接到嘉立创 EDA 专业版 4.1.128 的 `lceda-pro`。

```powershell
# 建议每次验证用隔离的 WISHBOARD_HOME（以下在仓库根目录执行，PowerShell）
$env:WISHBOARD_HOME = (New-Item -ItemType Directory -Force runs\usb_c_3v3_breakout).FullName

wishboard run start --title "USB-C 5V 转 3.3V 小系统验证板" `
  --wish "USB-C 5V 输入，3.3V LDO 给 LED、按键和 3P 排针供电，验证多电源域/NC/自动布线"
wishboard lceda init --name WishBoard
wishboard lceda build --ir examples\usb_c_3v3_breakout\board_ir.json

# 第 1 次自动布线：候选生成；会漏连 USB-C 个别同网络焊盘，判 partial
wishboard lceda autoroute --mode keep --timeout 180

# 人工后处理：补齐 J1-B4A9 VBUS（底层绕行）+ 右侧外壳 GND 成组连接 + 右侧 GND 簇改底层绕行 + 丝印位号/人机标识
.venv\Scripts\python.exe examples\usb_c_3v3_breakout\postroute_polish.py runs\usb_c_3v3_breakout

# 再跑一次 keep 自动布线刷新量测与 pass 状态，再取证/导出/关会话
wishboard lceda autoroute --mode keep --timeout 180
wishboard lceda evidence
wishboard lceda export
wishboard lceda close
```

`board_ir.json` 可由同目录 `gen_board_ir.py` 重新生成（生成结果与仓库内文件一致）。`postroute_polish.py` 是可读的 live-session 后处理脚本，可重复运行（按线网/坐标/文本去重，不会重复加线或加字）；如几何改动，需要同步更新其中的坐标。

## 实测结果（4.1.128，2026-12-22，全新隔离 home17，板框 1500×1050mil，新布局）

| 阶段 | 结果 |
|---|---|
| `build` | 13 器件 / 7 网络；全引脚去向校验通过；ERC `0 errors / 0 warnings`；原理图↔PCB 网表 `7↔7`、`0 mismatch`；焊盘网络核对通过；板框 `x0,y+50,1500×1050mil`；原理图 3 个功能块 + A4 图框/标题栏 |
| 第 1 次 `autoroute --mode keep`（ULTRA_FAST） | **`partial`**：作业 1620ms、飞线 29→2（`GND` / `VBUS_5V` 各 1 条）、`tracks=113`、过孔 4、总长 5554.89mil；DRC 4 个 `No Connection`。漏连：① `J1` 左端 VBUS 焊盘 `B4A9`（185.5,-262.4）孤立；② 右侧外壳脚 `J1-3/4` + `A1B12` GND 簇孤立于主 GND；另有 `R2-1`/`A4B9` 端点缺口由第二次 `keep` 自动补短段修平。其余 5 网已布通、无间距违规 |
| 人工后处理（新布局坐标） | ① VBUS：`B4A9` 顶层短桩到过孔 `(185.5,-300)` → 底层 `y=-470` 绕开 `R1/R2` 到过孔 `(555,-450.6)` → 顶层短段接 `C1` 上焊盘；② 右侧 USB-C 外壳 GND 簇用底层走线沿连接器上围周长绕回左侧外壳脚 `J1-1`（避开 `Slot Region`）；③ 删除从 `SW1` 本体穿过的 7 段顶层 GND 干线，在 `C3/C4` GND 间打 GND 过孔 `(870,-530)`，底层沿板底 `y=-955` 接 `SW1-4`，并从右侧 `x=1460` 上绕到 `J2-2` 北侧（避开底层 `J2-3` BTN 斜线），使 `D1/J2/SW1` 右侧 GND 并入主地；④ 全部位号移到轮廓外空白处（`R1/R2` 到 `y=-495`，输出电容 `C4/C3` 到新位，`R4` 在 `(1040,-580)`），隐藏 `rotation=180` 的 `D1`、`J1` 倒置属性并叠加正立丝印字符串，补 `3V3/GND/BTN/LED/+ /KEY/板名` 丝印 |
| 第 2 次 `autoroute --mode keep`（保留手工铜） | **`pass`**：813ms、飞线 0、7/7 网络有长度、过孔 7、导线 127、总长 8346.22mil、线宽 10–24mil、`checkDetailed` DRC `passed`（0 错、非 incomplete）；件外廓重叠检查 0 对 |
| D3 取证 | ERC `0/0`，DRC `passed` 0，网表 `7↔7`、`0 mismatch` |
| `export` | 导出 8 个制造/文档/渲染文件：`gerber.zip`、`bom.csv`、`pick_and_place.csv`、`pcb_netlist.net`、`pcb_doc.pdf`、`pcb.png`、`schematic.png`、`bom_summary.json` |

## 这次实测踩到的布局 / 自动布线 / API 限界

1. **布局不能只校验锚点在板框内**：`validate_ir` 只检查器件 anchor，不检查旋转后的外廓包围盒；旧版因此出现 `C2` 与 `U1` 外廓重叠（x≈53.08、y≈25.20mil）及 `R4/SW1` 2.4mil、`R3/D1` 2.6mil 过近。新流程在布局后读 `.epcb2` 解析真实封装世界 bbox，逐器件检查“重叠=0 + 邻件留 20–35mil 通道”，再跑自动布线；布局按 `输入电容 10uF→100nF→LDO→100nF→10uF→负载` 排成直线，避免去耦跨级。
2. **连接器朝向与板框包络都要按坐标核实**：`TYPE-C-31-M-12` 在 `J1` 默认 `rotation=0` 时，本体从焊盘行向板内延伸、开口朝板内；改为 `rotation=180` 后开口朝板上边/板外，但本体前端在 world y≈`+35.55mil`，会超出 `y=0` 的初版板框约 35.55mil（实图会看到黄色外廓“出板”）。因此把板框上边向上扩到 `y=+50mil`（板高 1000→1050mil），本体完整落在板框内、前端距板边约 14.45mil，同时不移动任何器件与走线。改朝向后焊盘行翻到 `y=-262.4`，电源/CC 走线几何也随之变化，必须用导出 `pcb.png` 放大确认板框是否真正包住连接器外廓，不能只看封装原点。
3. **自动布线不认连接器槽孔、也不保证多焊盘连接器全部连通**：本次 `J1` 同网络的 2 个 VBUS 焊盘 + 4 个外壳 GND 脚，`ULTRA_FAST` 只连了部分，留 2 条飞线导致 `partial`；且 `Slot Region` 会挡住底层直穿连接器的补线（违规 clearance≈1.18mil），需绕连接器上围/外侧。补线后重跑 `mode=keep` 才能刷新量测为 `pass`。
4. **DRC 抓不到所有机械/观感问题**：`SW1` 开关中心没有铜/禁布对象，自动布线的顶层 GND 斜线从开关体内穿过时 DRC 仍为 0 错，只有放大看渲染图才能发现；新布局还删掉了穿过 `SW1` 的顶层 GND 干线，改由板底/板右底层绕行。这类问题要按 `autoroute-spec.md` 的视觉自检清单人工改线。
5. **旋转 180° 的位号渲染**：实测 4.1.128 中 `rotation=180` 的器件（`D1`、以及转正后的 `J1`）其 `Designator` 属性即使 `rotation` 设为 `0` 或 `180`、回读正常，渲染仍是倒置；当前做法是隐藏该属性并用 `pcb_PrimitiveString.create` 叠加正立的 `D1` / `J1` 丝印文字。后续可把该能力收敛进驱动/IR。
6. **图纸模板默认位号**：A4 图纸模板放置后会占用 `U1`，与真实 LDO `U1` 冲突（`DUPLICATE_DESIGNATOR`）；驱动已在放置后先 `sch_SourcePrimitiveComponent.update(... designator:'SHEET')` 改名再隐藏，并有回归测试。
7. **USB-C 16P 剩余 6 个 NC 红叉密集**：`TYPE-C-31-M-12` 符号引脚间距固定，6 个信号 NC 红叉与引脚号部分重叠，属符号观感限界；为保留正品系统库器件不做替换。