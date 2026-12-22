# usb_c_3v3_breakout：USB-C 5V → 3.3V 小系统验证板

第二块端到端验证板（`examples/usb_c_3v3_breakout/board_ir.json`）：用于验证 **外部 IR**、多电源域（`VBUS_5V` / `VOUT_3V3` / `GND`）、显式 NC、连接器外壳接地、A4 原理图分块布局与观感、连接器朝向、确定性布局、**按内容收紧的圆角矩形板框**、**底层 GND 整板覆铜 + 热焊盘 + 安装孔**，以及官方自动布线限界。

> 本目录只提交可复用的 IR、生成脚本与后处理脚本；Gerber/BOM/截图等生成物按仓库约定不入库，运行后落在本次 run 的 `artifacts/`。当前最终工程与预览同步在 **`exports/usb_c_3v3_breakout_v4/`**（全新目录，避免覆盖 EDA 仍打开的旧工程引起回写混合），可直接用嘉立创 EDA 专业版打开 `WishBoard/WishBoard.eprj3`；旧 `exports/usb_c_3v3_breakout/` 已作废，请先关闭其标签页。

## 电路与物料

- 电源：USB-C 16P 受电口 `J1`（`C165948`，`TYPE-C-31-M-12`）→ 双 CC 5.1k 下拉识别 → `C1 10uF + C2 100nF` 输入滤波 → `U1 XC6206P332MR-G`（`C5446`，SOT-23-3，200mA 3.3V LDO）→ `C3 10uF + C4 100nF` 输出滤波 → `3V3`。
- 指示/交互：`R3 1k` + `D1` 红色 LED（`KT-0603R`）；`R4 10k` 上拉 + `SW1` 6×6 轻触开关；`J2` 1×3P 2.54mm 排针（`3V3 / GND / BTN`）。
- 板框：**按内容收紧的圆角矩形**（`board.outline_mil`，单位 mil、世界坐标 Y 向上）——`x30..1485, y+50..-990`，1455×1040mil（约 37.0×26.4mm），四角 `radius=50mil`（1.27mm）；左边距 J1 56.1mil、右边距 J2 45mil、顶边距 USB-C 前端 14.45mil（贴边连接器结构预留）、底边距 SW1 71.9mil。13 个器件、7 个网络。IR 同时支持普通矩形、带 `radius` 的圆角矩形与任意简单多边形；校验覆盖多边形面积/自相交/点在板内（含边界）、圆角锚点、覆铜与安装孔参数。
- 板框灵活设计（4.1.128 实测）：`board.outline_mil` 可写矩形 `{x,y,width,height,radius?,line_width?}`，或任意简单多边形 `{points:[[x,y],...],line_width?}`（首点可重复写在末尾闭合）；驱动分别映射到 `pcb_MathPolygon.createPolygon(['R', x,y,w,h,0,radius])` 与点路径 `[x0,y0,'L',x1,y1,...]`。多边形顶点直接使用与器件布局相同的世界坐标（Y 向上），自动布线、DRC、PCB 导出图和 Gerber 导出均能识别。**规范约束**：“灵活”指尺寸贴合内容、可选小圆角/真实结构限位；多边形缺口/凸台只在外壳、安装或接口确有结构需求时使用，不为消空白切单个按键凸台等异形，板框应为制造与装配服务。
- 原理图：A4 图框 + 标题栏，按功能分 **3 块**（`schematic.blocks`）——① USB-C 5V 输入与 CC 识别（J1/R1/R2）；② 3.3V LDO 稳压与输出滤波（C1/C2/U1/C3/C4）；③ 指示灯 / 按键 / 排针（R3/D1/R4/SW1/J2）。块框包住全部符号、电源符号文字和位号，标题/注释不压线。
- PCB 朝向与板框包络：`J1` 放在板子上边，`placement.rotation=180`，USB-C 开口朝板上边/板外，焊盘行朝板内（`y≈-262.4mil`），R1/R2 紧邻焊盘行放在 `y=-390mil`（与 J1 外廓留约 48mil），并按真实 CC 引脚左右对位：`R2(CC2, x=236)` 对准 `J1-B5(211.1)`、`R1(CC1, x=320)` 对准 `J1-A5(329.21)`，CC 全部顶层直连不交叉换层；`J2` 在右上边，按键/LED 在板内可操作区。`TYPE-C-31-M-12` 本体外廓在 rot180 后 world y≈`-253.8..+35.55mil`，板框上边定在 `y=+50mil`，前端距板边约 14.45mil，**本体不超出板框**。

## 布局 v4（主链对齐 + R1/R2 对位 CC + 按键模块居中 + 返修间隙）

- 主电源/LED 链拉成一条水平中轴 `y=-460`：`C1 10uF(500)` → `C2 100nF(590)` → `U1(716, VIN/VOUT 同轴)` → `C4 100nF(840)` → `C3 10uF(932)` → `R3(1055)` → `D1(1210)`；`J1(280,-165,180)`，`R1(CC1, 320,-390,90)`、`R2(CC2, 236,-390,90)`，`J2(1290,-100,0)`。
- 按键模块以 `x=1060` 为轴：`R4(1060,-620)` 在 `SW1(1060,-800)` 正上方，间隙 36mil，视觉与受力居中。
- 13 个封装外廓零重叠；相邻外廓间隙 26–43mil，其中 `C2-U1` 42.9mil、`U1-C4` 40.9mil（约 1mm，给 SOT-23 输入/输出滤波与烙铁返修留通道），`R4-SW1` 36mil，`R1/R2-J1` 约 48mil。R1/R2 之间外廓间距 32mil，R2 左缘 210 距左 VBUS 24mil 主干中心 185.5 为 12.5mil、R1 右缘 346 距右 VBUS 主干中心 374.49 为 16.5mil（主干铜边净距更宽，DRC 0 错）。
- 底层整面 GND 覆铜（`board.copper_pours`：`layer=2, net=GND, inset=10, fill=solid, priority=0`）承担地回流，顶层保持走线/丝印可读；SMD 地焊盘用短桩 + 过孔下地，USB-C 后侧两个外壳槽孔焊盘在底层补线与前侧地相连。**没有做顶层实心 GND 覆铜**：双面实心 GND 会让预览整板被顶层红铜覆盖、顶层走线不可读；需要双面地平面时优先四层板或加网络高亮检查，不要盲铺顶层满铜。
- 2×M2 非金属化安装孔（`board.mounting_holes`，孔径 `87mil`≈2.2mm，`plated=false`）放在底部左右 `(110,-890)`、`(1360,-890)`，避让按键、标题丝印和圆角弧线；丝印标 `M2`。安装孔用 `PCB_PrimitivePad.create` 落盘，`padNumber` 用单空格 `' '`（空字符串会触发 EDA JS 异常；`MH1` 会在孔内显示字样）。
- 丝印统一层级：器件位号（`U1/C1..C4/R1..R4/SW1/J1`）避开焊盘/过孔/走线，`J1`/`D1` 因 rot180 隐藏原倒置属性并叠加正立字符串；接口与功能标注 `3V3/GND/BTN`、`+ LED`、`KEY`、`J1`、`D1`、`M2`、板名 `WishBoard v1.0` 与副标题 `USB-C 5V -> 3V3`；`R3` 与 `+`、`LED` 留出间距不连读。
- `J1` 四个外壳/EH 脚（`J1-1..4`）接 `GND`；未用的 6 个 USB-C 信号脚与 `SW1-2/3` 共 8 个脚显式标 NC（`no_connects`）。

## 焊接与 SMT 工艺考虑（原型 / 小批量）

- **封装选型**：全部阻容用 0603/0805、LDO 用 SOT-23-3、按键 6×6、排针 2.54mm；不追 0201/0402，手工烙铁与常规 SMT 都易焊，BOM 均为系统库正品料。
- **单面贴装 + 混装顺序**：SMD 全部在顶层，THT（`SW1`/`J2` 与 `J1` 外壳脚）在正面；生产顺序为先 SMT 回流（`J1` 细间距焊盘、阻容、`U1`），再补焊通孔/外壳脚。LED `+` 标在阳极侧，排针标 `3V3/GND/BTN`，旋转 180° 的 `J1/D1` 位号已转正。
- **间距按工艺留余量（外廓 bbox）**：`R1/R2` 与 USB-C `J1` 约 48mil（1.2mm），给细间距焊盘返修/烙铁留空间；`R4` 与 `SW1` 36mil（0.91mm）；`C1-C2`、`C4-C3` 26–27mil；`C2-U1 42.9mil`、`U1-C4 40.9mil`（约 1mm）；`R1/R2` 间 32mil（0.81mm）且共用中间一个 GND 过孔，减少地过孔数量并让底部 GND 连线更短。
- **板边与热焊盘**：除贴边 USB-C `J1` 外，`SW1` 下缘距板底边 71.9mil（1.83mm）、`R4` 下缘距板底边约 74mil（1.88mm），`J2` 上缘距板顶 100mil（2.54mm）、右缘距板边 45mil（1.14mm），四角 50mil 圆角不切任何器件外廓/丝印。底层 GND 覆铜后，8 个 GND 通孔焊盘（`J1` 外壳/地脚、`SW1-4`、`J2-2`）设置为 `Divergent` 热焊盘（`divergenceSpacing=10, divergenceLineWidth=8, divergenceAngle=45`），避免手工/返修时大铜面吸热；回读 `heatWelding` 8 个均为 `Divergent`，`pcb_Drc.checkDetailed` 通过。
- **安装孔**：底部两个 M2 NPTH 孔仅作机械固定；周围无铜/无丝印压边。
- **生产提示 / fiducials 评估**：本板是低密度 0805/SOT-23 + 模块/排针原型，无批量贴片产线的光学定位需求；3 个 fiducial 会占用版面无必要，**本轮不加**，保留为可选能力（`PCB_PrimitivePad.create` 的 `MARK_POINT` 未在本轮实测）。若后续批量 SMT，再在工艺边补 2–3 个 1mm 圆形阻焊开窗 fiducial、工艺边和钢网；USB-C 细间距焊盘保证阻焊桥与 0.10–0.12mm 钢网开孔。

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
  --wish "USB-C 5V 输入，3.3V LDO 给 LED、按键和 3P 排针供电，验证多电源域/NC/覆铜/热焊盘/安装孔/自动布线"
wishboard lceda init --name WishBoard
wishboard lceda build --ir examples\usb_c_3v3_breakout\board_ir.json

# 第 1 次自动布线：只作为信号候选；会漏连 VBUS 并撞连接器槽孔，判 partial
wishboard lceda autoroute --mode keep --timeout 180

# 人工后处理：清掉自动布线的 GND/VBUS 铜，重建顶层 VBUS、GND 短桩+过孔入底层地、热焊盘、丝印/丝印标题
.venv\Scripts\python.exe examples\usb_c_3v3_breakout\postroute_polish.py runs\usb_c_3v3_breakout

# 只读量测当前布线（不改铜，避免二次 autoroute 写回冗余铜）；再取证/导出/关会话
wishboard lceda measure
wishboard lceda evidence
wishboard lceda export
wishboard lceda close
```

`board_ir.json` 可由同目录 `gen_board_ir.py` 重新生成（生成结果与仓库内文件一致）。`postroute_polish.py` 是可读的 live-session 后处理脚本：每次先删除全部 `GND`/`VBUS_5V` 走线与过孔再重建，因此可重复运行；如几何改动，需要同步更新其中的坐标。**重要：polish 后不要再跑 `autoroute --mode keep`**——官方引擎会把已经手工完成的铜当成未完成对象并写回大量冗余导线（本板旧版实测会额外写回 56 根 GND/VBUS 线，长度 3770→6380mil）。量测请用只读的 `wishboard lceda measure`（落盘 `artifacts/route_measure.json`）。给用户打开新版本工程时务必导出到**全新目录**（如 `exports/usb_c_3v3_breakout_v4/`），不要覆盖用户 EDA 已打开的旧工程路径，否则 EDA 会用旧内存回写混合 UUID 结构。

## 实测结果（4.1.128，2026-12-22，全新隔离 home23，v4 布局 + 底层 GND 覆铜 + 安装孔 + 热焊盘）

| 阶段 | 结果 |
|---|---|
| `build` | 13 器件 / 7 网络；全引脚去向校验通过；ERC `0 errors / 0 warnings`；原理图↔PCB 网表 `7↔7`、`0 mismatch`；焊盘网络核对通过；板框回读 `shape=rounded_rect`（`x30..1485, y+50..-990, radius=50`）；底层 GND 覆铜 1 个（`GND_BOTTOM`, layer 2）、`poured_count=1`；安装孔 2 个（`diameter=87, plated=false`）；布线前 DRC 仅 7 个 `Connection Error`（未布线正常状态） |
| 第 1 次 `autoroute --mode keep`（ULTRA_FAST，后处理前） | **`partial`**：作业 1628ms、飞线 24→1（仅 `VBUS_5V`）、`tracks=102`、过孔 3、总长 5161.66mil、线宽 10–24mil；DRC 2 项（连接器槽孔间距/未连接，需人工整理）。CC1/CC2 已全部在顶层直连（`USB_CC1` 103.32mil、`USB_CC2` 109.90mil），无交叉换层。官方布线器仍不保证 USB-C 多焊盘 VBUS/外壳地全部连通 |
| 人工后处理（`postroute_polish.py`，v4 幂等脚本） | ① 删除全部自动/旧 `GND` 与 `VBUS_5V` 铜，避免底层长 U 形 VBUS 切割地平面、碰撞 `R1/R2` GND 过孔；② `VBUS_5V` **全走顶层 24mil**：`B4A9` 从 `(185.50,-262.40)` 下到 `y=-458` 后 45° 到 `(205,-477.5)`，水平沿 `R2/R1` 下方到 `(378.13,-477.5)`，45° 汇到 `(435,-420.63)`；`A4B9` 从 `(374.49,-262.40)` 下到 `y=-360.12` 后 45° 汇到同一节点，再水平入 `C1 pad1(500,-420.63)`，经 `C1→C2→U1 pin3` 顶层馈电；③ R1/R2 底部 GND 焊盘 `(236,-419.66)`/`(320,-419.66)` 用 16mil 顶层短线共享中间过孔 `(278,-419.66)`（12/24mil）入底层地；其余 SMD GND 焊盘打 16mil 短桩 + 过孔接底层地平面，`A1B12` 单独向右下打孔（避开双侧 VBUS），USB-C 后侧两个外壳槽孔焊盘用底层 16mil 线连到前侧地；④ 8 个 GND 通孔焊盘异步设置 `Divergent` 热焊盘并回读确认；⑤ 整理位号（R1 移 `(320,-530)`、R2 移 `(236,-530)`）、板名、排针/按键/LED 极性丝印与 M2 标记 |
| 后处理最终只读量测（`lceda measure`，不触发布线） | **`pass`（只读快照）**：飞线 0、7/7 网络有长度、过孔 10、导线 68、总长 3770.54mil、线宽 10–24mil、`checkDetailed` DRC `passed`（0 错、非 incomplete）、`heatWelding` 回读 8 个 `Divergent`。**不再二次 autoroute**（旧版二次 keep 会多写 56 根 GND/VBUS 线，总长升到 6380.35mil） |
| D3 取证（`lceda evidence`） | ERC `0/0`，DRC `passed` 0，网表 `7↔7`、`0 mismatch`，无 only_sch/only_pcb/differing |
| `export` | 导出 8 个制造/文档/渲染文件：`gerber.zip`、`bom.csv`、`pick_and_place.csv`、`pcb_netlist.net`、`pcb_doc.pdf`、`pcb.png`、`schematic.png`、`bom_summary.json`；干净工程交付到 `exports/usb_c_3v3_breakout_v4/WishBoard/WishBoard.eprj3`（`.eprj3` 仅 1 board/1 schematic/1 sheet/1 pcb，文件内 UUID 一致） |

## 实测踩到的布局 / 覆铜 / API 限界

1. **布局不能只校验锚点在板框内，也要按焊接/SMT 留间距**：`validate_ir` 只检查器件 anchor，不检查旋转后的外廓包围盒；v4 在布局后读 `.epcb2` 世界 bbox 复核“重叠=0 + 邻件留 26–43mil”，并把 `C2-U1`/`U1-C4` 放宽到约 41–43mil（≈1mm 返修通道）。主链统一到 `y=-460`、按键模块围绕 `x=1060` 居中，`R1/R2` 与真实 CC 引脚对位（不交叉换层），比机械排号更接近人手画板。
2. **连接器朝向与板框包络都要按坐标核实**：`TYPE-C-31-M-12` 默认 `rotation=0` 时开口朝板内；改为 `placement.rotation=180` 后开口朝板上边/板外，但本体前端在 world y≈`+35.55mil`，需要把板框上边扩到 `y=+50mil` 才能完整包住（前端距板边约 14.45mil）。改朝向后焊盘行翻到 `y=-262.4`，电源/CC 走线几何也随之变化；导出 `pcb.png` 放大确认连接器/圆角弧线是否真正包住外廓。
3. **官方自动布线只适合当信号候选**：首轮后处理前对 `VBUS_5V` 与连接器 `Slot Region` 仍判 `partial`（1628ms、飞线 1、DRC 2）；且若把 VBUS 换到底层绕长 U 形，DRC 可能通过但底层地平面被切出长槽，并挤占 `R1/R2` 地过孔通道——本板最终选择**底层整面 GND、VBUS 全顶层**，底层地保持完整。自动布线结果必须结合飞线、DRC、平面完整性（看预览/覆铜）和放大图复核，不能只看 `ok`；**手工后处理后绝不二次 autoroute**，用只读 `lceda measure` 刷新指标。
4. **覆铜 API 与热焊盘 API 的持久性差异**：`pcb_PrimitivePour.create(net, layer, complexPolygon, fillMethod, preserveSilos, name, priority, lineWidth, lock)` 可用，创建后必须 `pcb_PrimitivePour.rebuildAllCopperRegions()` 并检查 DRC；`pcb_PrimitivePad.modify(id, {heatWelding:{...}})` 会被接受但**不持久化字段**，回读为空。正确方式是 primitive async：`const a = p.toAsync(); a.setState_HeatWelding({connectionMethod:'Divergent', divergenceSpacing:10, divergenceLineWidth:8, divergenceAngle:45}); await a.done();`，再 `getState_HeatWelding()` 回读确认。
5. **安装孔 padNumber 的 4.1.128 坑**：`padNumber=''` 会让 EDA JS 抛 `Cannot read properties of null (reading 'map')`，`'MH1'` 会在孔内渲染字样；改用单空格 `' '` 后建孔、DRC、预览均正常。
6. **双面实心 GND 的预览可读性**：试过顶层+底层都铺实心 GND，预览整板被红色顶层铜覆盖、顶层红线几乎看不见；本板只保留底层地平面，顶层留白给走线和丝印。后续若做双面板双面地，需在判定中加“顶层走线可读性/网络高亮检查”或直接上四层板。
7. **DRC 抓不到所有机械/观感问题**：`SW1` 开关中心没有铜/禁布对象，走线从开关体内穿过时 DRC 仍可能 0 错，需放大看渲染图；旋转 180° 器件的位号会倒置，当前隐藏属性并叠加正立 `pcb_PrimitiveString`；`Designator` 原点为 `LEFT_BOTTOM`，x 是文字左边界，靠板边/过孔放置要留余量并放大确认。
8. **图纸模板默认位号**：A4 图纸模板放置后会占用 `U1`，与真实 LDO `U1` 冲突（`DUPLICATE_DESIGNATOR`）；驱动已在放置后把模板改名为 `SHEET` 并隐藏，有回归测试。
9. **USB-C 16P 剩余 6 个 NC 红叉密集**：`TYPE-C-31-M-12` 符号引脚间距固定，6 个信号 NC 红叉与引脚号部分重叠，属符号观感限界；为保留正品系统库器件不做替换。
10. **交付工程必须防 EDA 旧标签回写**：若用户已经用 EDA 打开旧导出路径，覆盖同名文件会被其内存状态回写成两套 board/schematic/PCB UUID 混合的坏工程；重新交付必须复制到全新目录（本版 `exports/usb_c_3v3_breakout_v4/`），验证 `.eprj3` 仅一套 active UUID 且 `PCB1.epcb2`/`P1.esch2` 内部 UUID 与索引一致。
11. **灵活板框实测与限界**：`createPolygon` 的 `['R',x,y,w,h,rotation,round]` 圆角参数与点路径 `[x0,y0,'L',x1,y1,...]` 均可用；IR 校验会拒绝顶点不足、零面积、自相交板框，并要求器件 anchor 落在板框内；但仍不检查封装完整外廓（含圆角弧线切割）或丝印文字是否越出板边——必须配合 `.epcb2` 世界 bbox 与放大看 `pcb.png`。经验：板框应为制造和装配服务，非矩形边要有明确结构理由。