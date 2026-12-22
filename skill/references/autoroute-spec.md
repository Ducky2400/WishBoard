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
```

MCP：`lceda.autoroute`（参数 `board` / `mode` / `timeout_s` / `widths` / `checkpoint`）。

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

驱动层把原始测量写入 `artifacts/autoroute.json`，并把摘要合并进 `verification.json` 的 `autoroute` 字段。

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
4. **视觉不达标**（电源线宽不够、绕远、瓶颈、孤岛、天线 stub）：局部手工修，修完跑 `lceda evidence` + `lceda export` 重新出图复核；线宽默认值不满足电流时在规范/BoardSpec 中调整 `widths` 或手工加粗。
5. **回滚注意**：先 `wishboard lceda close`（或 `wishboard rollback` 自动关闭本次运行会话），再回滚，之后 `wishboard lceda init` 重新打开同一个工作区骨架工程；**不要在会话仍打开时回滚磁盘文件**，否则编辑器双向同步会把回滚覆盖掉。

## 5. 强制视觉自检清单（看 `pcb_autoroute.png` 与 `schematic.png`）

自动布线完成后，智能体必须导出渲染图（`wishboard lceda export` 或 `lceda.autoroute` 的截图）并逐项检查，在时间线/记录里写下结论：

- [ ] 电源路径短粗、线宽符合分级；没有用细线（10 mil）拉电源主干
- [ ] 没有绕大圈、跨板长蛇形线；关键信号（时钟、USB、传感器）路径合理
- [ ] 没有明显瓶颈：走线全部挤在单层或单通道，或过孔异常密集
- [ ] 没有悬空/细长「天线」stub、孤岛铜皮；未连通网络（飞线）为 0
- [ ] 走线没有穿过连接器本体/机械槽孔、开关/按键/大件本体内部（DRC 不一定报，需放大看图）
- [ ] 丝印位号可读、未压焊盘、旋转器件位号未倒置；极性标识清晰（以 `schematic.png`/渲染图为准）
- [ ] 天线净空区无走线无覆铜；安装孔周围禁布区无铜
- [ ] DRC 截图/结果与渲染图一致；DRC `passed` 且无 `incomplete`

> 视觉检查发现的问题若属于可自动判定项（飞线、DRC、线宽），应回到 `autoroute.json` 数值核对；审美与布局合理性写进文字说明，不伪造数值。

## 6. 实测样例（4.1.128 · CLI_Smoke 副本）

- 清空布线后飞线 5 条 → `ULTRA_FAST` 作业 ~0.8s 完成（进度 2%→100%）→ 飞线回到 0；日志「已写回：过孔 8、导线 26」；实测过孔 8、导线 26、线宽 10–16 mil；PCB DRC `checkDetailed`：`state=passed, totalCount=0`；网络总长度下降（$1N4 1563→1242 mil，GND 1536→1459 mil）。这一结果仅作**样例**，不代表其他板子也这么快/这么稳；每次仍按本规范实测分级。
- 新建空骨架板直接跑自动布线：作业 `failed`（`AUTO_ROUTE_FAILED`：未读到板框），驱动正确判为 `failed`，并保留检查点与截图供排查。
- **第二块验证板 `examples/usb_c_3v3_breakout`（13 器件 / 7 网络 / 收紧圆角矩形板框 `x30..1485,y+50..-990,radius=50`，USB-C + LDO + LED/按键/3P 排针，`J1 rotation=180` 开口朝板上边/板外，板框上边 `y=+50mil` 完整包住连接器本体，含焊接/SMT 间距与整体布局优化）**：
  - 布局与板框：按内容收紧为 1455×1040mil 圆角矩形（约 37.0×26.4mm，四角半径 50mil，比例均衡、无小凸台异形），左下留白放标题块 `(300,-790)/(300,-845)`，与左上 USB-C、右上排针、右下按键形成四角对角平衡；仍按左→右电源流摆 `C1 10uF(515)→C2 100nF(605)→U1(710)→C4 100nF(830)→C3 10uF(920)→R3(990)+D1(1135)`，`R4` 在 `SW1` 上方 `(1040,-620)`（距 SW1 35.9mil），`R1/R2` 在 `y=-390`（距 J1 47.5mil）；`R4`/`SW1` 距底边 74/71.9mil，邻件外廓间距 21.9–47.5mil、重叠 0（详情见示范 README）。
  - 第 1 次 `ULTRA_FAST`（`mode=keep`）810ms 完成、飞线 29→2（`GND`/`VBUS_5V` 各 1）、tracks 117、过孔 4、总长 5542.71mil → **`partial`：DRC 6 项**——4 个 `No Connection`（`J1` 左端 VBUS 焊盘 `B4A9` 孤立；右侧外壳 `J1-3/4` + `A1B12` GND 簇未并入主 GND；`R2-1`/`A4B9` 端点缺口由第二次 `keep` 自动补短段修平）+ 2 条 `Track` 与 `Slot Region` 的 `Safe Spacing`（本板首轮自动布线把 `A1B12` 地线从 `x=408` 竖直向上穿槽孔区，clearance≈1.18mil）。圆角板框未引入新的首轮异常。说明自动布线器不保证多焊盘连接器同网络全部连通，也不识别连接器槽孔禁布；
  - 人工用顶层短桩 + 底层 `y=-470` 绕行把 `B4A9` VBUS 接到 `C1` 上方过孔 `(555,-450.6)`，按 `A1B12→(406,-266.3)→(417.8,-278.1)→(449.3,-278.1)→(451.3,-276.2)→(451.3,-232.9)` 顶层绕回 `J1-4`，底层沿连接器上围周长连接右侧外壳 GND 簇到左侧 `J1-1`；删除从 `SW1` 本体穿过的 7 段顶层 GND 干线，改为 `(870,-530)` GND 过孔→底层 `y=-530` 到 `x=1245`→沿按键右侧 `x=1245` 下行→板底 `y=-950`→`SW1-4`，另一支从 `(870,-530)` 上到 `y=-30` → `x=1290` → `J2-2` 北侧（避开底层 `J2-3` BTN 斜线）；再跑 `mode=keep` 保留手工铜 → **`pass`**：810ms、飞线 0、7/7 网络有长度、过孔 7、导线 128、总长 7978.53mil（比旧矩形版短 343mil）、线宽 10–24mil、DRC `passed` 0 错；
  - **注意**：① 自动布线器不识别连接器本体/槽孔禁布，底层补线若直穿槽孔区会被 DRC 抓（clearance≈1.18mil），需绕行；底层手工绕行还必须避开已有其他网络底层线（例如 `J2-3` BTN 斜线），否则 `Safe Spacing` 仍会报错；② 穿过 `SW1` 开关中心的 GND 斜线当时 DRC 为 0 错（开关中心无铜/禁布对象），靠放大看 `pcb.png` 才发现并人工绕行；③ `rotation=180` 的 `D1` 与转正后的 `J1`，`Designator` 属性改 `rotation` 仍倒置，需隐藏属性并用正立丝印字符串；④ 自动布线后必须放大看位号是否被走线穿过、是否越出板边/圆角（本次 `R1/R2` 位号下移到 `y=-530` 避开 VBUS；`SW1` 位号放开关上方右侧 `(1110,-665)`；底层 GND 沿按键左侧会压 `KEY`，改走右侧 `x=1245`）。因此视觉自检必须专门看连接器槽孔、开关/按键本体、旋转器件位号方向、连接器同网络引脚是否全连与板边/圆角净空，数值 pass 不等于可以免看。详细复现与数据见 `examples/usb_c_3v3_breakout/README.md`。

## 7. 与其他规范的关系

- 布线顺序、线宽分级与丝印要求见 `pcb-playbook.md`；阶段验收与 `verification.json` 字段见 `checklists.md`。
- 自动布线是 `D3`（DRC/网表）之外的可追溯证据：`verification.json.autoroute` 只记录实测摘要，不替代 `drc.errors` 与 `netlist.*` 的自动采集。