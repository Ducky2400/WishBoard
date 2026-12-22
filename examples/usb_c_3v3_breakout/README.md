# usb_c_3v3_breakout：USB-C 5V → 3.3V 小系统验证板

第二块端到端验证板（`examples/usb_c_3v3_breakout/board_ir.json`）：用于验证 **外部 IR**、多电源域（`VBUS_5V` / `VOUT_3V3` / `GND`）、显式 NC、连接器外壳接地、A4 原理图分块布局与观感、连接器朝向、确定性布局与官方自动布线限界。

> 本目录只提交可复用的 IR、生成脚本与后处理脚本；Gerber/BOM/截图等生成物按仓库约定不入库，运行后落在本次 run 的 `artifacts/`。

## 电路与物料

- 电源：USB-C 16P 受电口 `J1`（`C165948`，`TYPE-C-31-M-12`）→ 双 CC 5.1k 下拉识别 → `C1 10uF + C2 100nF` 输入滤波 → `U1 XC6206P332MR-G`（`C5446`，SOT-23-3，200mA 3.3V LDO）→ `C3 10uF + C4 100nF` 输出滤波 → `3V3`。
- 指示/交互：`R3 1k` + `D1` 红色 LED（`KT-0603R`）；`R4 10k` 上拉 + `SW1` 6×6 轻触开关；`J2` 1×3P 2.54mm 排针（`3V3 / GND / BTN`）。
- 板框：1500×1050 mil（上边 `y=+50mil`，下边 `-1000mil`；比初版上扩 50mil 把 USB-C 本体完整包进板框）；13 个器件、7 个网络。
- 原理图：A4 图框 + 标题栏，按功能分 **3 块**（`schematic.blocks`）——① USB-C 5V 输入与 CC 识别（J1/R1/R2）；② 3.3V LDO 稳压与输出滤波（C1/C2/U1/C3/C4）；③ 指示灯 / 按键 / 排针（R3/D1/R4/SW1/J2）。块框包住全部符号、电源符号文字和位号，标题/注释不压线；不再是简单测试板的“不分块自然排布”。
- PCB 朝向与板框包络：`J1` 放在板子上边，`placement.rotation=180`，USB-C 开口朝板上边/板外，焊盘行朝板内（`y≈-262.4mil`），R1/R2 紧邻焊盘行放在 `y=-390mil`（与 J1 外廓留 47.5mil）；`J2` 在右上边，按键/LED 在板内可操作区。`TYPE-C-31-M-12` 本体外廓在 rot180 后 world y≈`-253.8..+35.55mil`，板框上边定在 `y=+50mil`，前端距板边约 14.45mil，**本体不超出板框**。
- PCB 布局按真实人画法从左到右拉通电源流：`C1 10uF(515)` → `C2 100nF(605)` → `U1(710)` → `C4 100nF(830)` → `C3 10uF(920)` → `R3(990)` + `D1(1135)`；按键区把 `R4` 从 `C4/SW1` 夹缝中移出、水平放在 `SW1` 上方 `(1040,-620)`。全板 13 个器件世界外廓两两零重叠，相邻关键间距：`C1-C2 26.4mil`、`C2-U1 21.9mil`、`U1-C4 36.9mil`、`C4-C3 26.4mil`、`R3-D1 32.6mil`、`R4-SW1 35.9mil`、`R1/R2-J1 47.5mil`；旧版 `C2/U1` 重叠（x≈53.08、y≈25.20mil）与 `R4/SW1` 2.4mil、`R3/D1` 2.6mil 贴边问题全部消除。
- `J1` 四个外壳/EH 脚（`J1-1..4`）接 `GND`（真实工程规范）；未用的 6 个 USB-C 信号脚与 `SW1-2/3` 共 8 个脚显式标 NC（`no_connects`）。

## 焊接与 SMT 工艺考虑（原型 / 小批量）

- **封装选型**：全部阻容用 0603/0805、LDO 用 SOT-23-3、按键 6×6、排针 2.54mm；不追 0201/0402，手工烙铁与常规 SMT 都易焊，BOM 均为系统库正品料。
- **单面贴装 + 混装顺序**：SMD 全部在顶层，THT（`SW1`/`J2` 与 `J1` 外壳脚）在正面；生产顺序为先 SMT 回流（`J1` 细间距焊盘、阻容、`U1`），再补焊通孔/外壳脚。LED `+` 标在阳极侧，排针标 `3V3/GND/BTN`，旋转 180° 的 `J1/D1` 位号已转正。
- **间距按工艺留余量（外廓 bbox）**：`R1/R2` 从 `y=-380` 下移到 `y=-390`，与 USB-C `J1` 外廓间隙 37.5→47.5mil（1.21mm），给细间距焊盘返修/烙铁留空间；`R4` 从 `y=-635` 上移到 `y=-620`，与 `SW1` 间隙 20.9→35.9mil（0.91mm），避免贴装/返修时紧贴开关塑料体；`C1-C2`/`C4-C3` 26.4mil（0.67mm）、`R3-D1` 32.6mil（0.83mm）、`U1-C4` 36.9mil（0.94mm）。
- **已知偏紧处**：`C2-U1` 21.9mil（0.56mm）属常规 SMT 可接受范围（≥0.5mm 工艺基线），但 SOT-23 旁手工返修空间偏紧；若以手焊/返修优先，下一版可把 `C1/C2` 整体左移或把 `U1` 右移 10–15mil 换约 1mm 返修通道。当前保留 `C2` 靠近 `U1` 输入脚，优先满足去耦 ≤2–3mm 目标。
- **板边与热焊盘**：除贴边 USB-C `J1` 外，`SW1` 下缘距板底 81.9mil（2.08mm）、`J2` 上缘距板顶 100mil（2.54mm），贴片/焊接不顶板边；v0 未铺铜，无焊盘上过孔/大铜面散热问题；若后续加 GND 覆铜，THT 地孔（`J1` 外壳、`SW1-4`、`J2-2`）应使用热焊盘（thermal relief）并在小阻容两端保持对称铜/走线，减少立碑与偏位。
- **生产提示（v0 未自动生成）**：批量 SMT 下单时补 2–3 个 1mm 圆形光学定位点（fiducials，阻焊开窗）、拼板工艺边和钢网；USB-C 细间距焊盘需保证阻焊桥与合适开孔（0.5mm pitch 常用 0.10–0.12mm 钢网）。当前原型适合手工焊接或小批量热风/过炉。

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

# 人工后处理：补齐 J1-B4A9 VBUS（底层绕行）+ 右侧外壳 GND 成组连接/槽孔冲突修复 + 右侧 GND 簇改底层绕行 + 丝印位号/人机标识
.venv\Scripts\python.exe examples\usb_c_3v3_breakout\postroute_polish.py runs\usb_c_3v3_breakout

# 再跑一次 keep 自动布线刷新量测与 pass 状态，再取证/导出/关会话
wishboard lceda autoroute --mode keep --timeout 180
wishboard lceda evidence
wishboard lceda export
wishboard lceda close
```

`board_ir.json` 可由同目录 `gen_board_ir.py` 重新生成（生成结果与仓库内文件一致）。`postroute_polish.py` 是可读的 live-session 后处理脚本，可重复运行（按线网/坐标/文本去重，不会重复加线或加字）；如几何改动，需要同步更新其中的坐标。

## 实测结果（4.1.128，2026-12-22，全新隔离 home18，板框 1500×1050mil，含焊接/SMT 间距布局）

| 阶段 | 结果 |
|---|---|
| `build` | 13 器件 / 7 网络；全引脚去向校验通过；ERC `0 errors / 0 warnings`；原理图↔PCB 网表 `7↔7`、`0 mismatch`；焊盘网络核对通过；板框 `x0,y+50,1500×1050mil`；原理图 3 个功能块 + A4 图框/标题栏 |
| 第 1 次 `autoroute --mode keep`（ULTRA_FAST） | **`partial`**：作业 1624ms、飞线 29→2（`GND` / `VBUS_5V` 各 1 条）、`tracks=117`、过孔 4、总长 5542.71mil；DRC 6 项（2 条 `Track` 与 `Slot Region` 的 `Safe Spacing` + 4 个 `No Connection`）。漏连：① `J1` 左端 VBUS 焊盘 `B4A9`（185.5,-262.4）孤立；② 右侧外壳脚 `J1-3/4` + `A1B12` GND 簇孤立于主 GND（`R2-1`/`A4B9` 端点缺口由第二次 `keep` 自动补短段修平）；③ `R1/R2` 下移后首轮自动布线把 `A1B12` 的 GND 从 `x=408` 竖直向上穿过连接器 `Slot Region`（`clearance≈1.18mil`） |
| 人工后处理（新布局坐标） | ① VBUS：`B4A9` 顶层短桩到过孔 `(185.5,-300)` → 底层 `y=-470` 绕开 `R1/R2` 到过孔 `(555,-450.6)` → 顶层短段接 `C1` 上焊盘；② 外壳 GND：删除穿 `Slot Region` 的 x=408 支路，按 `A1B12→(406,-266.3)→(417.8,-278.1)→(449.3,-278.1)→(451.3,-276.2)→(451.3,-232.9)` 顶层绕回 `J1-4`，并用底层沿连接器上围周长接到左侧 `J1-1`；③ 删除从 `SW1` 本体穿过的 7 段顶层 GND 干线，在 `C3/C4` GND 间打 GND 过孔 `(870,-530)`，底层沿板底 `y=-955` 接 `SW1-4`，并从右侧 `x=1460` 上绕到 `J2-2` 北侧（避开底层 `J2-3` BTN 斜线）；④ 位号移到轮廓外空白处（`R1/R2` 到 `y=-530` 避开底层 VBUS，`R4` 位号 `(1040,-568)`），隐藏 `rotation=180` 的 `D1`、`J1` 倒置属性并叠加正立丝印字符串，补 `3V3/GND/BTN/LED/+ /KEY/板名` 丝印 |
| 第 2 次 `autoroute --mode keep`（保留手工铜） | **`pass`**：816ms、飞线 0、7/7 网络有长度、过孔 7、导线 128、总长 8321.53mil、线宽 10–24mil、`checkDetailed` DRC `passed`（0 错、非 incomplete）；器件外廓重叠检查 0 对 |
| D3 取证 | ERC `0/0`，DRC `passed` 0，网表 `7↔7`、`0 mismatch` |
| `export` | 导出 8 个制造/文档/渲染文件：`gerber.zip`、`bom.csv`、`pick_and_place.csv`、`pcb_netlist.net`、`pcb_doc.pdf`、`pcb.png`、`schematic.png`、`bom_summary.json` |

## 这次实测踩到的布局 / 自动布线 / API 限界

1. **布局不能只校验锚点在板框内，也要按焊接/SMT 留间距**：`validate_ir` 只检查器件 anchor，不检查旋转后的外廓包围盒；旧版因此出现 `C2` 与 `U1` 外廓重叠（x≈53.08、y≈25.20mil）及 `R4/SW1` 2.4mil、`R3/D1` 2.6mil 过近。新流程在布局后读 `.epcb2` 解析真实封装世界 bbox，逐器件检查“重叠=0 + 邻件留 21.9–47.5mil”；同时按 SMT/返修工艺把 `R4` 与 `SW1` 间距拉到 35.9mil、`R1/R2` 与 `J1` 间距拉到 47.5mil，位号 `R1/R2` 下移到 `y=-530` 避开底层 VBUS 蓝色走线。布局仍按 `输入电容 10uF→100nF→LDO→100nF→10uF→负载` 排成直线，避免去耦跨级。
2. **连接器朝向与板框包络都要按坐标核实**：`TYPE-C-31-M-12` 在 `J1` 默认 `rotation=0` 时，本体从焊盘行向板内延伸、开口朝板内；改为 `rotation=180` 后开口朝板上边/板外，但本体前端在 world y≈`+35.55mil`，会超出 `y=0` 的初版板框约 35.55mil（实图会看到黄色外廓“出板”）。因此把板框上边向上扩到 `y=+50mil`（板高 1000→1050mil），本体完整落在板框内、前端距板边约 14.45mil，同时不移动任何器件与走线。改朝向后焊盘行翻到 `y=-262.4`，电源/CC 走线几何也随之变化，必须用导出 `pcb.png` 放大确认板框是否真正包住连接器外廓，不能只看封装原点。
3. **自动布线不认连接器槽孔、也不保证多焊盘连接器全部连通**：本次 `J1` 同网络的 2 个 VBUS 焊盘 + 4 个外壳 GND 脚，`ULTRA_FAST` 只连了部分，留 2 条飞线导致 `partial`；且 `Slot Region` 会挡住底层直穿连接器的补线（违规 clearance≈1.18mil）以及从 `x=408` 竖直穿过连接器区域的顶层 GND 支路，需绕连接器上围/下缘外侧。补线后重跑 `mode=keep` 才能刷新量测为 `pass`。
4. **DRC 抓不到所有机械/观感问题**：`SW1` 开关中心没有铜/禁布对象，自动布线的顶层 GND 斜线从开关体内穿过时 DRC 仍为 0 错，只有放大看渲染图才能发现；新布局还删掉了穿过 `SW1` 的顶层 GND 干线，改由板底/板右底层绕行。这类问题要按 `autoroute-spec.md` 的视觉自检清单人工改线。
5. **旋转 180° 的位号渲染**：实测 4.1.128 中 `rotation=180` 的器件（`D1`、以及转正后的 `J1`）其 `Designator` 属性即使 `rotation` 设为 `0` 或 `180`、回读正常，渲染仍是倒置；当前做法是隐藏该属性并用 `pcb_PrimitiveString.create` 叠加正立的 `D1` / `J1` 丝印文字。后续可把该能力收敛进驱动/IR。
6. **图纸模板默认位号**：A4 图纸模板放置后会占用 `U1`，与真实 LDO `U1` 冲突（`DUPLICATE_DESIGNATOR`）；驱动已在放置后先 `sch_SourcePrimitiveComponent.update(... designator:'SHEET')` 改名再隐藏，并有回归测试。
7. **USB-C 16P 剩余 6 个 NC 红叉密集**：`TYPE-C-31-M-12` 符号引脚间距固定，6 个信号 NC 红叉与引脚号部分重叠，属符号观感限界；为保留正品系统库器件不做替换。