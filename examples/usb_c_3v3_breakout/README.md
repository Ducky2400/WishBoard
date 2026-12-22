# usb_c_3v3_breakout：USB-C 5V → 3.3V 小系统验证板

第二块端到端验证板（`examples/usb_c_3v3_breakout/board_ir.json`）：用于验证 **外部 IR**、多电源域（`VBUS_5V` / `VOUT_3V3` / `GND`）、显式 NC、连接器外壳接地、A4 原理图观感、确定性布局与官方自动布线限界。

> 本目录只提交可复用的 IR、生成脚本与后处理脚本；Gerber/BOM/截图等生成物按仓库约定不入库，运行后落在本次 run 的 `artifacts/`。

## 电路与物料

- 电源：USB-C 16P 受电口 `J1`（`C165948`，`TYPE-C-31-M-12`）→ 双 CC 5.1k 下拉识别 → `C1 10uF + C2 100nF` 输入滤波 → `U1 XC6206P332MR-G`（`C5446`，SOT-23-3，200mA 3.3V LDO）→ `C3 10uF + C4 100nF` 输出滤波 → `3V3`。
- 指示/交互：`R3 1k` + `D1` 红色 LED（`KT-0603R`）；`R4 10k` 上拉 + `SW1` 6×6 轻触开关；`J2` 1×3P 2.54mm 排针（`3V3 / GND / BTN`）。
- 板框：1500×1000 mil；13 个器件、7 个网络；简单测试板按真实人画图习惯**不分块**、不堆额外网络标签。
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

# 第 1 次自动布线：候选生成；USB-C 本体/槽孔处会被 DRC 抓到 partial
wishboard lceda autoroute --mode keep --timeout 180

# 人工后处理：VBUS 绕行连接器 + GND SW1 支路改底层绕行 + 丝印位号/人机标识
.venv\Scripts\python.exe examples\usb_c_3v3_breakout\postroute_polish.py runs\usb_c_3v3_breakout

# 再跑一次 keep 自动布线刷新量测与 pass 状态，再取证/导出/关会话
wishboard lceda autoroute --mode keep --timeout 180
wishboard lceda evidence
wishboard lceda export
wishboard lceda close
```

`board_ir.json` 可由同目录 `gen_board_ir.py` 重新生成（生成结果与仓库内文件一致）。`postroute_polish.py` 是可读的 live-session 后处理脚本，可重复运行（按线网/坐标/文本去重，不会重复加线或加字）；如几何改动，需要同步更新其中的坐标。

## 实测结果（4.1.128，2026-12-22）

| 阶段 | 结果 |
|---|---|
| `build` | 13 器件 / 7 网络；全引脚去向校验通过；ERC `0 errors / 0 warnings`；原理图↔PCB 网表 `7↔7`、`0 mismatch`；焊盘网络核对通过 |
| 第 1 次 `autoroute --mode keep`（ULTRA_FAST） | `partial`：1627ms、飞线 29→0，但 **DRC 1 error**——`VBUS_5V` 顶层 24mil 竖线从 `J1` 焊盘 `B4A9` 向下穿过 USB-C 本体并擦到机械槽孔区域（`Slot Region`，违规点约 `(378.42, -117.54)`，clearance≈1.18mil）。自动布线器不识别连接器本体/槽孔禁布 |
| 人工后处理 | 把 VBUS 改到底层绕过连接器；删除穿过 `SW1` 开关中心的顶层 GND 斜线，改到底层沿开关外侧回 `C4` GND 过孔；位号移到焊盘/轮廓外并转正，补 `3V3/GND/BTN/LED/+ /KEY/D1/板名` 丝印 |
| 第 2 次 `autoroute --mode keep`（保留手工铜） | **`pass`**：804ms、飞线 0、7/7 网络有长度、过孔 7、导线 128、总长 6853.6mil、线宽 10–24mil、`checkDetailed` DRC `passed`（0 错、非 incomplete） |
| D3 取证 | ERC `0/0`，DRC `passed` 0，网表 `7↔7`、`0 mismatch` |
| `export` | 8 个文件：`gerber.zip`、`bom.csv`、`pick_and_place.csv`、`pcb_netlist.net`、`pcb_doc.pdf`、`pcb.png`、`schematic.png`、`bom_summary.json` |

## 这次实测踩到的自动布线 / API 限界

1. **自动布线不认连接器占地**：会从 USB-C 焊盘直线穿过本体、擦碰机械槽孔；`PCB_Drc.checkDetailed` 能抓到（判 `partial`），必须人工改线后重跑 `mode=keep` 刷新量测。
2. **DRC 抓不到所有机械/观感问题**：`SW1` 开关中心没有铜/禁布对象，自动布线的顶层 GND 斜线从开关体内穿过时 DRC 仍为 0 错，只有放大看渲染图才能发现；这类问题要按 `autoroute-spec.md` 的视觉自检清单人工改线。
3. **旋转 180° 的 LED 位号**：`D1` 器件 `rotation=180` 时，实测 4.1.128 里 `Designator` 属性即使 `rotation` 设为 `0` 或 `180`、回读正常，渲染仍是倒置；当前做法是隐藏该属性并在下方用 `pcb_PrimitiveString.create` 画正立的 `D1` 丝印文字。后续可把该能力收敛进驱动/IR。
4. **图纸模板默认位号**：A4 图纸模板放置后会占用 `U1`，与真实 LDO `U1` 冲突（`DUPLICATE_DESIGNATOR`）；驱动已在放置后先 `sch_SourcePrimitiveComponent.update(... designator:'SHEET')` 改名再隐藏，并有回归测试。
5. **USB-C 16P 剩余 6 个 NC 红叉密集**：`TYPE-C-31-M-12` 符号引脚间距固定，6 个信号 NC 红叉与引脚号部分重叠，属符号观感限界；为保留正品系统库器件不做替换。