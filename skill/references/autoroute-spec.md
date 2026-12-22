# 自动布线：调用规范与效果衡量（autoroute spec）

> 适用版本：嘉立创 EDA 专业版 4.1.128 实测校准；接口签名与枚举以 `lceda-pro doc api` 现查为准。
> 核心立场：**官方自动布线是「候选生成器」，不是「一键完成」**。完成时间、布通率和走线质量会波动；每次调用都要可复现、可测量、可回退，不达标不声称「布通」。

## 1. 调用前置（缺一不可）

1. **画布状态**：当前激活目标 PCB 文档并等就绪，否则可能停在 fan-out 或返回 `DOCUMENT_NOT_ACTIVE`。
2. **设计状态**：
   - 原理图 ERC 0 错、网表定稿；PCB 已由原理图更新，器件/网络/焊盘网络与期望一致；
   - 布局完成（结构件、连接器、去耦、天线净空已核对），已打检查点（`wishboard lceda autoroute` 默认自动创建 `pre_autoroute`）；
   - 板框在 `BOARD_OUTLINE` 层闭合——没有闭合板框会直接 `AUTO_ROUTE_FAILED`；
   - 关键网络（电源主干、USB 差分、晶振、传感器长线）优先手工布或先设好网络类线宽/优先级，把自动布线用于剩余网络。
3. **层与规则**：
   - 只取启用信号层（`type === "SIGNAL" && layerStatus === 1`），按层分配方向（默认偶数层 `V`、奇数层 `H`，即 Top 竖 / Bottom 横；多层板类推）；不用未启用层、机械层或丝印层。
   - 线宽单位 **mil**（1oz 铜保守默认，可由规范/规格覆盖，驱动层 `DEFAULT_AUTOROUTE_WIDTHS`）：`power_5v` 24mil（≈0.6mm，5V/VBUS 主干）、`power_3v3` 16mil（≈0.4mm，3V3/VCC/VDD 主干）、`gnd` 16mil（未铺铜时；整板铺铜以铺铜和缝合孔为准）、`signal` 10mil（≈0.25mm，普通信号）。可用 `--widths` 覆盖。
   - 网络类按优先级从高到低匹配：`PWR_5V`（`VBUS*`/`5V*`/`+5V`/`*_5V`/`VIN`/`BAT*`）→ `PWR_3V3`（`*3V3*`/`*3.3V*`/`VCC*`/`VDD*`）→ `GND`（`GND`/`AGND`/`DGND`/`PGND`）→ `SIG`（`*` 兜底）。通配符/正则语义用 `doc api` 的 `IPCB_AutoRouteNetClass` 复核。
   - 差分对由驱动从当前设计读取后填入 `pairClasses`，读不到时留空（底层接口见 `lceda-api-notes.md`）。

## 2. 标准调用方式

用侧车驱动，不要手写零散 JS（驱动已固化检查点、轮询、停滞检测、取消与量测）：

```bash
# 推荐：先建检查点 → 极速引擎 → 自动量测 → 分级
wishboard lceda autoroute --mode keep --timeout 180
# 推倒重布（会移除已有导线/过孔；仅用于试错回退后的重来）
wishboard lceda autoroute --mode remove
# 覆盖线宽（JSON，单位 mil）
wishboard lceda autoroute --widths '{"signal":10,"power_3v3":16,"gnd":16}'
# 只读量测当前铜（不启动自动布线、不改铜；人工后处理后的最终验收必须用这个）
wishboard lceda measure
```

MCP：`lceda.autoroute`（参数 `board` / `mode` / `timeout_s` / `widths` / `checkpoint`）。`measure` 为 CLI 专用；人工后处理（如 `postroute_polish.py`）之后的最终量测走 `wishboard lceda measure`，落盘 `artifacts/route_measure.json`（`mode=measure_current`、`read_only=true`）。

### 2.1 参数语义（4.1.128 实测）

- `optimization`：`ULTRA_FAST`（默认，先出候选）、`FASTER`、`COMPLETION`。想兼顾质量时，在记录好 `ULTRA_FAST` 结果与检查点后再以 `COMPLETION` 重跑对比，仍按同一套衡量口径判定。
- `existingPrimitiveMode`：`KEEP` 保留已有铜（用于保留手工关键网络；已有走线/过孔原样保留、不被优化），`REMOVE` 移除已有布线后重布。
- **极速引擎忽略** `RoutingNets` / `cornerStyle` / `ignoreNets` / `layers` 等顶层字段；网络由 `engineConfig.classes` 与 `skipNets` 控制；`engineConfig` 可整体省略 `{}`，数组整体替换、`null` 覆盖默认值；参数结构错误会在返回 `jobId` 前抛 `INVALID_PARAM`。完整参数结构用 `doc api` 查 `IPCB_AutoRoutingProps` / `EPCB_AutoRoutingOptimization` / `IPCB_AutoRouteEngineConfig`，或直接用驱动。

### 2.2 作业生命周期

1. 启动自动布线只返回作业句柄，**不代表布通**。
2. 驱动轮询作业状态：`state ∈ queued | running | completed | failed | canceled`，`progress 0–100`，失败带 `error { code, message }`，可能带 `partial`。
3. 超时或进度停滞（默认停滞阈值 `min(90s, max(20s, timeout/2))`）必须取消作业——取消/超时会丢弃本次几何，不会留下半成品铜。
4. 结束后读取作业日志，保留尾部（含「已写回：过孔 N、导线 M」统计）作为证据。
5. 作业完成后**至少等 1.2s** 再量测（回写与画布状态异步）；量测后缩放到全部图元并截图。
6. 视觉自检：必须把 `pcb_autoroute.png` 交给多模态模型/人目视检查（见第 5 节），不能只看数字。底层方法名与签名见 `lceda-api-notes.md` / `doc api`。

## 3. 效果衡量口径（每次调用都测）

驱动层把自动布线的原始测量写入 `artifacts/autoroute.json`，并把摘要合并进 `verification.json` 的 `autoroute` 字段。**人工后处理之后只用只读量测 `wishboard lceda measure`**（`artifacts/route_measure.json`，同一套指标与 `pass/partial` 判定），**禁止为了拿指标再跑一次 `autoroute --mode keep`**。

| 维度 | 指标 | 采集方式 | 判定 |
|---|---|---|---|
| 作业健康 | `job.state`、`elapsed_ms`、`timed_out`、`error`、`partial`、进度时间线 | 驱动轮询作业状态 | 必须 `completed`，非超时/取消/失败 |
| 连接完整性 | `before/after.ratlines` 飞线总数与剩余网络、`connections` | 驱动分页读取飞线并汇总 | `after.ratlines == 0` 才可判 pass；否则列出未布通网络 |
| 网络与线长 | `nets` 数量、`routed_nets`（长度>0）、`zero_length_nets`、总长度 mil | 驱动读取所有网络长度 | 网络数 > 0；0 长度网络列入问题清单 |
| 可制造 | `drc.errors`、`passed`、`state`、`incomplete`、`failed_items`、分组计数、样例 | 驱动详细 DRC，异常降级并标 `incomplete` | 必须 `state=="passed"`、`errors==0`、`failed_items==0`、`incomplete==false` |
| 物理实现 | 过孔数 `vias`、导线数 `tracks.count`、线宽 `min_width_mil/max_width_mil` | 驱动统计过孔与导线对象 | 记录并与目标线宽分级对照；电源线宽不足需手修 |
| 引擎写回 | 日志尾部（已写回过孔/导线/铺铜数） | 作业日志尾部 | 与 `after` 实测交叉核对 |
| 视觉质量 | `pcb_autoroute.png` | 画布截图存 `artifacts/` 与 `screenshots/` | 目视清单见第 5 节，必须留文字结论 |

> 详细 DRC 结果的 `state` 可为 `notChecked / checking / passed / failed / incomplete`；`failedItems > 0` 表示结果不完整；若直接抛 `INCOMPLETE_RESULT` 必须按未通过处理（驱动会尝试简版结果，仍拿不到则记 `errors≥1` 且 `incomplete=true`），绝不当作通过。

## 4. 分级与回退策略

驱动层 `classify_autoroute` 的唯一分级规则：

| 分级 | 条件 |
|---|---|
| `pass` | 作业 `completed` 且未超时；DRC `passed`（0 错、`failedItems=0`、非 incomplete）；`after.ratlines == 0`；PCB 网络数 > 0 |
| `partial` | 作业 `completed` 但上述任一未达标（如仍有飞线 / DRC 未过 / 网络数为 0） |
| `failed` | 作业 `failed` / `canceled` / 超时 / 启动即失败（如缺板框） |

### 不达标怎么办（最多 2 次自动重试，之后转人工或换路线）

1. **`failed` 且错误是环境类**（如缺板框、`DOCUMENT_NOT_ACTIVE`）：先修前置条件再重跑；不计入布线质量重试。
2. **`partial` 有残留飞线**：看 `after.ratline_nets` 与日志：
   - 可尝试换 `mode=remove` 推倒重布一次（已有 `pre_autoroute` 检查点，失败可回滚）；
   - 或先手工布瓶颈网络后 `mode=keep` 跑一次；
   - 仍不行则手工布剩余网络，禁止把 `partial` 写成「已布通」。
3. **`partial` DRC 未过**：按 `drc.groups` 归类修复（间距 → 线宽/间距规则或手工挪线；短路/间距/未连通优先），修完重跑 DRC 与量测；修不好回滚检查点换策略。
4. **视觉不达标**（电源线宽不够、绕远、瓶颈、孤岛、天线 stub）：局部手工修，修完跑 `lceda evidence` + `lceda export` 重新出图复核；线宽默认值不满足电流时调整 `widths` 或手工加粗。**手工成稿后禁止再跑 `autoroute --mode keep` 刷新状态**：官方引擎会把已完成的铜当未完成对象，额外写回大量冗余 GND/VBUS 导线并破坏成稿；量测改用只读 `lceda measure`。
5. **回滚注意**：先 `wishboard lceda close`（或 `wishboard rollback` 自动关闭本次运行会话），再回滚，之后 `wishboard lceda init` 重新打开同一个工作区骨架工程；**不要在会话仍打开时回滚磁盘文件**，否则编辑器双向同步会把回滚覆盖掉。

## 5. 强制视觉自检清单（看 `pcb_autoroute.png` 与 `schematic.png`）

自动布线完成后，必须导出渲染图（`wishboard lceda export` 或 `lceda.autoroute` 的截图）并逐项检查，在时间线/记录里写下结论：

- [ ] 电源路径短粗、线宽符合分级；没有用细线（10 mil）拉电源主干
- [ ] 没有绕大圈、跨板长蛇形线；关键信号（时钟、USB、传感器）路径合理
- [ ] 没有明显瓶颈：走线全部挤在单层或单通道，或过孔异常密集
- [ ] 没有悬空/细长「天线」stub、孤岛铜皮；未连通网络（飞线）为 0
- [ ] 走线没有穿过连接器本体/机械槽孔、开关/按键/大件本体内部（DRC 不一定报，需放大看图）
- [ ] 丝印位号可读、未压焊盘、旋转器件位号未倒置；极性标识清晰
- [ ] 天线净空区无走线无覆铜；安装孔周围禁布区无铜；覆铜已重建铜区并回读 `pours/poured_count`，无孤岛/长槽切割地平面，THT 地焊盘热焊盘已回读确认
- [ ] DRC 截图/结果与渲染图一致；DRC `passed` 且无 `incomplete`

> 视觉检查发现的问题若属于可自动判定项（飞线、DRC、线宽），回到 `autoroute.json` 数值核对；审美与布局合理性写进文字说明，不伪造数值。

## 6. 实测样例与限界（只作参考，不是跨板保证）

- **小样例（CLI_Smoke 副本）**：清空布线后飞线 5 条 → `ULTRA_FAST` 约 0.8s 完成（进度 2%→100%）→ 飞线回到 0；日志「已写回：过孔 8、导线 26」；实测过孔 8、导线 26、线宽 10–16mil；DRC `passed`；网络总长度下降（$1N4 1563→1242mil，GND 1536→1459mil）。只作样例，其他板仍按本规范实测分级。
- **空骨架板**直接跑自动布线：作业 `failed`（`AUTO_ROUTE_FAILED`：未读到板框），驱动正确判 `failed` 并保留检查点与截图。
- **第二块验证板 `examples/usb_c_3v3_breakout` v4**：13 器件 / 7 网络 / 圆角矩形板框 / 底层整面 GND 覆铜 + 2×M2 NPTH；首轮 `ULTRA_FAST` 判 **`partial`**（漏连多焊盘 VBUS，DRC 2 项含连接器槽孔间距/未连接，CC1/CC2 已顶层直连）。人工后处理重建底层 GND、VBUS 全顶层 24mil、GND 短桩+过孔与热焊盘后，禁止二次 autoroute，只读 `lceda measure` 得 **`pass`**（飞线 0、7/7 网络有长度、导线 68、过孔 10、总长 3770.54mil、DRC 0、8 个热焊盘回读 `Divergent`）；`lceda evidence` ERC 0/0、DRC 0、网表 7↔7 0 不符。完整坐标、后处理步骤和旧版二次 keep 的反面数据见 `examples/usb_c_3v3_breakout/README.md`。
- **可迁移的判读要点**：① 官方自动布线只当**信号候选**，多焊盘同网络连通（VBUS、外壳地）和槽孔禁布要结合飞线/DRC + 放大图人工复核；② 电源主干和 GND 回流结合地平面完整性人工设计，低密度双面板常见「底层整面 GND、VBUS 顶层粗线」；③ 手工后处理后只读量测，不再 autoroute `keep`；④ 旋转 180° 位号、双面实心 GND 可读性、热焊盘持久性等布局/API 细节见 `examples/usb_c_3v3_breakout/README.md` 与 `lceda-api-notes.md`。

## 7. 与其他规范的关系

- 布线顺序、线宽分级与丝印要求见 `pcb-playbook.md`；阶段验收与 `verification.json` 字段见 `checklists.md`；直接写 API 的版本行为见 `lceda-api-notes.md`。
- 自动布线是 `D3`（DRC/网表）之外的可追溯证据：`verification.json.autoroute` 只记录实测摘要，不替代 `drc.errors` 与 `netlist.*` 的自动采集。