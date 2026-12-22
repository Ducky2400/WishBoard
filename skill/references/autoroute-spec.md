# 自动布线：调用规范与效果衡量（autoroute spec）

> 适用版本：嘉立创 EDA 专业版 4.1.128 实测校准（接口签名以 `lceda-pro doc api` 现查为准）。
> 核心立场：**官方自动布线是「候选生成器」，不是「一键完成」**。它的完成时间、布通率和走线质量都有波动；每次调用都必须可复现、可测量、可回退，不达标不声称「布通」。

## 1. 调用前置（缺一不可）

1. **画布状态**：当前必须激活目标 PCB 文档（`openDocument` + `waitForDocumentReady`），否则可能停在 fan-out 或返回 `DOCUMENT_NOT_ACTIVE`。
2. **设计状态**：
   - 原理图 ERC 0 错、网表定稿，PCB 已由原理图更新且器件/网络一致；
   - 布局完成（结构件、连接器、去耦、天线净空已核对），已打检查点（`wishboard lceda autoroute` 默认自动创建 `pre_autoroute`）；
   - 板框在 `BOARD_OUTLINE` 层闭合——没有板框时极速引擎会直接失败（`AUTO_ROUTE_FAILED`：「未读到板框」）；
   - 关键网络（电源主干、USB 差分、晶振、传感器长线）优先手工布或先在网络类里设好线宽/优先级，把自动布线用于剩余网络。
3. **层与规则**：
   - 只取启用信号层：`type === "SIGNAL" && layerStatus === 1`，按 `id` 升序分配方向（偶数层 `V`、奇数层 `H`，即 Top 竖 / Bottom 横；多层板以此类推）；
   - 不用未启用层、机械层或丝印层参与布线；
   - 线宽单位 **mil**（1oz 铜保守默认，可由规范/规格覆盖，驱动层 `DEFAULT_AUTOROUTE_WIDTHS`）：
     - `power_5v`: 24 mil（≈0.6mm，5V/VBUS 主干）
     - `power_3v3`: 16 mil（≈0.4mm，3V3/VCC/VDD 主干）
     - `gnd`: 16 mil（未铺铜时；若整板铺铜以铺铜与缝合孔为准）
     - `signal`: 10 mil（≈0.25mm，普通信号）
   - 网络类按**优先级从高到低**匹配：`PWR_5V` → `PWR_3V3` → `GND` → `SIG`（兜底 `*`）；通配符/正则语义用 `doc api` 的 `IPCB_AutoRouteNetClass` 复核；
   - 差分对从 `pcb_Drc.getAllDifferentialPairs()` 读取后填入 `pairClasses`，读不到时留空。

## 2. 标准调用方式

不要再手写零散 JS：用侧车驱动（内部已固化轮询、停滞检测、取消与测量）：

```bash
# 推荐：先建检查点 → 极速引擎 → 自动测量 → 分级
wishboard lceda autoroute --mode keep --timeout 180
# 推倒重布（会移除已有导线/过孔；仅用于试错回退后的重来）
wishboard lceda autoroute --mode remove
# 覆盖线宽（JSON，单位 mil）
wishboard lceda autoroute --widths '{"signal":10,"power_3v3":16,"gnd":16}'
# 只读量测当前铜（不启动自动布线、不改铜；人工后处理后的最终验收必须用这个）
wishboard lceda measure
```

MCP：`lceda.autoroute`（参数 `board` / `mode` / `timeout_s` / `widths` / `checkpoint`）。手工后处理（如 `postroute_polish.py`）之后的最终量测走 CLI `wishboard lceda measure`，落盘 `artifacts/route_measure.json`（`mode=measure_current`、`read_only=true`）。

### 2.1 参数要点（4.1.128 实测）

```js
const props = {
  optimization: EPCB_AutoRoutingOptimization.ULTRA_FAST,
  existingPrimitiveMode: EPCB_AutoRoutingExistingPrimitiveMode.KEEP, // 或 REMOVE
  engineConfig: {
    layers: [{ id: 1, dir: "V" }, { id: 2, dir: "H" }],
    classes: [
      { name: "PWR_5V", nets: ["VBUS*", "5V*", "+5V", "*_5V", "VIN", "BAT*"], width: 24, priority: 30 },
      { name: "PWR_3V3", nets: ["*3V3*", "*3.3V*", "VCC*", "VDD*"], width: 16, priority: 20 },
      { name: "GND", nets: ["GND", "AGND", "DGND", "PGND"], width: 16, priority: 15 },
      { name: "SIG", nets: ["*"], width: 10, priority: 1 }
    ],
    pairClasses: []
  }
};
const handle = await eda.pcb_Document.startAutoRouting(props); // → { jobId }
```

- `optimization` 枚举：`COMPLETION = 1`、`FASTER = 0`、`ULTRA_FAST = 2`（默认用极速先出候选）。
- `existingPrimitiveMode`：`KEEP = 保留已有铜`（默认，用于保留手工关键网络）、`REMOVE = 移除已有布线后重布`；`keep` 下已有走线/过孔原样保留，不会被优化。
- **极速引擎忽略** `RoutingNets` / `cornerStyle` / `ignoreNets` / `layers` 等顶层字段；网络由 `engineConfig.classes` 与 `skipNets` 控制；`engineConfig` 可整体省略 `{}`，数组整体替换、`null` 覆盖默认值；参数结构错误会在返回 `jobId` 前抛 `INVALID_PARAM`。
- 想兼顾 Completion 质量时，在记录好 `ULTRA_FAST` 结果与检查点后再以 `COMPLETION` 重跑对比（仍按同一套衡量口径判定），不盲信某一种档位。

### 2.2 作业生命周期

1. `startAutoRouting` 返回 `{ jobId }` 只代表作业已入队，**不代表布通**。
2. 轮询 `getAutoJobStatus(jobId)`：`state ∈ queued | running | completed | failed | canceled`，`progress 0–100`，失败带 `error { code, message }`，可能带 `partial`。
3. 超时或进度停滞（默认停滞阈值 `min(90s, max(20s, timeout/2))`）必须调用 `cancelAutoJob(jobId)`——**取消/超时会丢弃本次几何**，不会留下半成品铜。
4. 结束后读取 `getAutoJobLog(jobId)`，保留尾部日志（含「已写回：过孔 N、导线 M」统计）作为证据。
5. 作业完成后**至少等 1.2s** 再量测（回写与画布状态异步）；量测后再 `zoomToAllPrimitives` + `getCurrentRenderedAreaImage` 截图。
6. 视觉自检：必须把 `pcb_autoroute.png` 交给多模态模型/人目视检查（见第 5 节），不能只看数字。

## 3. 效果衡量口径（每次调用都测）

驱动层把自动布线的原始测量写入 `artifacts/autoroute.json`，并把摘要合并进 `verification.json` 的 `autoroute` 字段。人工后处理之后只用只读量测 `wishboard lceda measure`（`artifacts/route_measure.json`，同一套指标与 `pass/partial` 判定），**禁止为了拿指标再跑一次 `autoroute --mode keep`**。

| 维度 | 指标 | 采集方式 | 判定 |
|---|---|---|---|
| 作业健康 | `job.state`、`elapsed_ms`、`timed_out`、`error`、`partial`、进度时间线 | `getAutoJobStatus` 轮询 | 必须 `completed`，非超时/取消/失败 |
| 连接完整性 | `before/after.ratlines` 飞线总数与剩余网络、`connections` | `PCB_Document.getRatlines({limit,cursor})` 分页汇总 | `after.ratlines == 0` 才可判 pass；否则列出未布通网络 |
| 网络与线长 | `nets` 数量、`routed_nets`（长度>0）、`zero_length_nets`、总长度 mil | `PCB_Net.getAllNets()`（读 `length`） | 网络数 > 0；0 长度网络列入问题清单 |
| 可制造 | `drc.errors`、`passed`、`state`、`incomplete`、`failed_items`、分组计数、样例 | `PCB_Drc.checkDetailed({includeGroups:true})`，抛错则取 `getDrcResult()` 并标 `incomplete` | 必须 `state=="passed"`、`errors==0`、`failed_items==0`、`incomplete==false` |
| 物理实现 | 过孔数 `vias`、导线数 `tracks.count`、线宽 `min_width_mil/max_width_mil` | `PCB_PrimitiveVia.getAll()`、`PCB_PrimitiveLine.getAll()` | 记录并与目标线宽分级对照；电源线宽不足需手修 |
| 引擎写回 | 日志尾部（已写回过孔/导线/铺铜数） | `getAutoJobLog(jobId).logs` | 与 `after` 实测交叉核对 |
| 视觉质量 | `pcb_autoroute.png` | 画布截图存 `artifacts/` 与 `screenshots/` | 目视清单见第 5 节，必须留文字结论 |

> 注：`PCB_Drc.checkDetailed` 的 `state` 可为 `notChecked / checking / passed / failed / incomplete`；`failedItems > 0` 表示结果不完整；若直接抛 `INCOMPLETE_RESULT` 必须按未通过处理（驱动会尝试 `getDrcResult()`，仍拿不到则记 `errors≥1` 且 `incomplete=true`），绝不当作通过。

## 4. 分级与回退策略

驱动层 `classify_autoroute` 的唯一分级规则：

| 分级 | 条件 |
|---|---|
| `pass` | 作业 `completed` 且未超时；DRC `passed`（0 错、`failedItems=0`、非 incomplete）；`after.ratlines == 0`；PCB 网络数 > 0 |
| `partial` | 作业 `completed` 但上述任一未达标（如仍有飞线 / DRC 未过 / 网络数为 0） |
| `failed` | 作业 `failed` / `canceled` / 超时 / 启动即失败（如缺板框） |

### 不达标怎么办（最多 2 次自动重试，之后转人工或换路线）

1. **`failed` 且错误是环境类**（如缺板框 `BOARD_OUTLINE`、`DOCUMENT_NOT_ACTIVE`）：先修前置条件，再重跑；不计入布线质量重试。
2. **`partial` 有残留飞线**：看 `after.ratline_nets` 与日志：
   - 尝试换 `mode=remove` 推倒重布一次（已有 `pre_autoroute` 检查点，失败可回滚）；
   - 或手工先布瓶颈网络后再 `mode=keep` 跑一次；
   - 仍不行则手工布剩余网络，禁止把 `partial` 写成「已布通」。
3. **`partial` DRC 未过**：按 `drc.groups` 归类修复（间距→线宽/间距规则或手工挪线；短路/间距/未连通优先），修完重跑 DRC 与量测；修不好回滚检查点换策略。
4. **视觉不达标**（电源线宽不够、绕远、瓶颈、孤岛、天线 stub）：局部手工修，修完跑 `lceda evidence` + `lceda export` 重新出图复核；线宽默认值不满足电流时在规范/BoardSpec 中调整 `widths` 或手工加粗。**手工成稿后禁止再跑 `autoroute --mode keep` 刷新状态**：实测官方引擎会把已完成的铜当未完成对象，额外写回大量冗余 GND/VBUS 导线并破坏成稿；量测改用只读 `lceda measure`。
5. **回滚注意**：先 `wishboard lceda close`（或 `wishboard rollback` 自动关闭本次运行会话），再回滚，之后 `wishboard lceda init` 重新打开同一个工作区骨架工程；**不要在会话仍打开时回滚磁盘文件**，否则编辑器双向同步会把回滚覆盖掉。

## 5. 强制视觉自检清单（看 `pcb_autoroute.png` 与 `schematic.png`）

自动布线完成后，智能体必须导出渲染图（`wishboard lceda export` 或 `lceda.autoroute` 的截图）并逐项检查，在时间线/记录里写下结论：

- [ ] 电源路径短粗、线宽符合分级；没有用细线（10 mil）拉电源主干
- [ ] 没有绕大圈、跨板长蛇形线；关键信号（时钟、USB、传感器）路径合理
- [ ] 没有明显瓶颈：走线全部挤在单层或单通道，或过孔异常密集
- [ ] 没有悬空/细长「天线」stub、孤岛铜皮；未连通网络（飞线）为 0
- [ ] 走线没有穿过连接器本体/机械槽孔、开关/按键/大件本体内部（DRC 不一定报，需放大看图）
- [ ] 丝印位号可读、未压焊盘、旋转器件位号未倒置；极性标识清晰（以 `schematic.png`/渲染图为准）
- [ ] 天线净空区无走线无覆铜；安装孔周围禁布区无铜；覆铜已 `rebuildAllCopperRegions()` 重建且无孤岛/长槽切割地平面，THT 地焊盘热焊盘已回读确认
- [ ] DRC 截图/结果与渲染图一致；DRC `passed` 且无 `incomplete`

> 视觉检查发现的问题若属于可自动判定项（飞线、DRC、线宽），应回到 `autoroute.json` 数值核对；审美与布局合理性写进文字说明，不伪造数值。

## 6. 实测样例（4.1.128 · CLI_Smoke 副本）

- 清空布线后飞线 5 条 → `ULTRA_FAST` 作业 ~0.8s 完成（进度 2%→100%）→ 飞线回到 0；日志「已写回：过孔 8、导线 26」；实测过孔 8、导线 26、线宽 10–16 mil；PCB DRC `checkDetailed`：`state=passed, totalCount=0`；网络总长度下降（$1N4 1563→1242 mil，GND 1536→1459 mil）。这一结果仅作**样例**，不代表其他板子也这么快/这么稳；每次仍按本规范实测分级。
- 新建空骨架板直接跑自动布线：作业 `failed`（`AUTO_ROUTE_FAILED`：未读到板框），驱动正确判为 `failed`，并保留检查点与截图供排查。
- **第二块验证板 `examples/usb_c_3v3_breakout` v4（13 器件 / 7 网络 / 圆角矩形板框 `x30..1485,y+50..-990,radius=50` / 底层整面 GND 覆铜 + 2×M2 NPTH 安装孔，USB-C + LDO + LED/按键/3P 排针，`J1 rotation=180` 开口朝板上边/板外）**：
  - 布局与板框：1455×1040mil 圆角矩形（约 37.0×26.4mm、四角半径 50mil）；主链拉成 `y=-460` 水平中轴 `C1(500)→C2(590)→U1(716)→C4(840)→C3(932)→R3(1055)→D1(1210)`，`R4(1060,-620)` 在 `SW1(1060,-800)` 正上方（按键区以 `x=1060` 居中），`R1(CC1,x=320)/R2(CC2,x=236)` 在 `y=-390` 按真实 CC 引脚对位（距 J1 约 48mil，CC 顶层直连不交叉换层）；邻件外廓间隙 26–43mil（`C2-U1 42.9mil`、`U1-C4 40.9mil`≈1mm 返修通道，`R1/R2` 间 32mil），重叠 0；`board.copper_pours` 底层 GND（layer 2、inset 10、solid、`GND_BOTTOM`），`board.mounting_holes` 两个 M2 NPTH（87mil，底部左右 `(110,-890)`/`(1360,-890)`）。
  - 后处理前首轮 `ULTRA_FAST`（`mode=keep`）：**`partial`**，1628ms、飞线 24→1（仅 `VBUS_5V`）、`tracks=102`、过孔 3、总长 5161.66mil、DRC 2 项（连接器槽孔间距/未连接）；`USB_CC1` 103.32mil、`USB_CC2` 109.90mil 均顶层直连。官方引擎仍不保证 USB-C 多焊盘 VBUS/外壳地全部连通，且不识别 `Slot Region`。
  - `postroute_polish.py` 幂等后处理：删除全部自动/旧 `GND`+`VBUS_5V` 走线与过孔；`VBUS_5V` **全顶层 24mil**（`B4A9` 从 `(185.5,-262.4)` 下到 `y=-458`→45°到 `(205,-477.5)`→水平沿 `R2/R1` 下方到 `(378.13,-477.5)`→45°汇到 `(435,-420.63)`；`A4B9` 从 `(374.49,-262.4)` 下到 `y=-360.12`→45°汇到同点→水平入 `C1 pad1(500,-420.63)`，再 `C1→C2→U1 pin3`）；R1/R2 底部 GND 焊盘 `(236,-419.66)`/`(320,-419.66)` 用 16mil 短线共享中间过孔 `(278,-419.66)`（12/24mil）入底层地；其余 SMD GND 焊盘 16mil 短桩 + 过孔下底层地（`A1B12` 单独向右下打孔避开 VBUS）；USB-C 后侧两个外壳槽孔焊盘底层 16mil 线连到前侧地；8 个 GND 通孔焊盘设 `Divergent` 热焊盘并回读；**之后不再 autoroute**，只读 `lceda measure` 得 **`pass` 快照**：飞线 0、7/7 网络有长度、过孔 10、导线 68、总长 3770.54mil、线宽 10–24mil、DRC `passed` 0 错；`lceda evidence` ERC `0/0`、DRC 0、网表 `7↔7` 0 不符。
  - **反面教训（旧版实测）**：polish 之后又跑 `autoroute --mode keep`，引擎额外写回 56 根 GND/VBUS 导线（过孔 +1），导线 68→138、总长 3770→6380mil，出现狗腿/重复回路——所以手工成稿后只能用只读 `lceda measure`，不能二次 autoroute。
  - **判读要点**：① 官方自动布线只当**信号候选**，不能直接当最终铜；电源主干（尤其 VBUS）和 GND 回流要结合地平面完整性人工设计——VBUS 走底层绕长 U 形会切割地平面并挤占 `R1/R2` 地过孔通道，故最终 VBUS 全顶层、底层整面 GND；② 连接器 `Slot Region`、多焊盘同网络连通、开关中心走线 DRC 不一定抓全，必须看飞线/DRC + 放大图；③ `rotation=180` 的位号和 `Designator` 原点 `LEFT_BOTTOM` 需人工摆位/叠正立丝印并放大检查；④ 双面实心 GND 会让预览发红、顶层走线不可读，低密度双面板默认底层单面 GND；⑤ `pcb_PrimitivePad.modify({heatWelding})` 不持久化，必须用 primitive async `setState_HeatWelding` + `await done()` 回读；安装孔 `padNumber` 用单空格 `' '`；⑥ 给用户开的工程要复制到**全新导出目录**（本版 `exports/usb_c_3v3_breakout_v4/`），避免覆盖 EDA 仍打开的旧工程导致回写混合 UUID。详细复现与数据见 `examples/usb_c_3v3_breakout/README.md`。
## 7. 与其他规范的关系

- 布线顺序、线宽分级与丝印要求见 `pcb-playbook.md`；阶段验收与 `verification.json` 字段见 `checklists.md`。
- 自动布线是 `D3`（DRC/网表）之外的可追溯证据：`verification.json.autoroute` 只记录实测摘要，不替代 `drc.errors` 与 `netlist.*` 的自动采集。
