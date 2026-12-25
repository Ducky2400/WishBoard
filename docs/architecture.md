# WishBoard 架构：托管 + 旁观 + 安全网

## 1. 定位

- **AI 亲自画板**：AI 直接持有 `lceda-pro` 全套工具（`invoke`、Source API、自动布线、DRC、导出），工程内读写不拦截、不设审批。
- **WishBoard 不做门卫，做三样东西**：驾驶舱（旁观）、黑匣子（记录与回放）、安全网（检查点、看门狗、QA）。
- **唯一保留的人工点击**：真正花钱的付款下单（可配置为停在最后一步）。

## 2. 托管主循环

```
读文档 (doc api / doc format；官方 MCP 先 help→discover→call)
  → 工作区骨架建工程 (wishboard lceda init：最小 .eprj3 + open --path + waitForReady)
  → 结构化最小电路 IR（wishboard/circuit.py；校验网络/坐标/板框）
  → 画原理图（Source API 写入器件 + 显式网络名导线 + 电源符号；写后 ERC 0 错与网表逐项对账，失败即中止，不进入 PCB）
  → ERC 检查与修复（sch_Drc.check(true,false,true) 按 type 过滤；lceda evidence 自动写入）
  → 导入 PCB（open + activate → pcb_Document.importChanges(undefined,true)）→ 建板框(BOARD_OUTLINE 层 11) → 按 IR 坐标摆器件（mil）
  → 自动布线（wishboard lceda autoroute：pre_autoroute 检查点 → ULTRA_FAST 作业 → 轮询/取消 → 量测分级 → 截图；手工后处理后只用 `wishboard lceda measure` 只读量测，不再二次 autoroute）
  → PCB DRC（checkDetailed + 原理图↔PCB Protel2 网表比对）与修复（lceda evidence 自动写入）
  → 导出 Gerber / BOM / 坐标 / 网表 / PDF / 3D（可选）/ 渲染图（lceda export 无对话框存盘）
  → 渲染图目视自检 + QA 报告与下单清单
```

### 最小电路自动闭环（v0 · 4.1.128 实测）

`wishboard/circuit.py` 的 IR 描述“器件（立创料号+库内名称+原理图坐标+属性位置+布局坐标）、期望网络表、导线折线（`net` 可选）、电源符号、图纸/标题栏、可选功能块外框与标题（`blocks`，复杂页用，简单测试电路可为空）、图面注释（`texts`）、未用引脚显式 NC（`no_connects`）、板框（矩形/带 `radius` 圆角矩形，或 `points:[[x,y],...]` 任意简单多边形，世界坐标 mil、Y 向上）、可选整板覆铜（`board.copper_pours`：net/layer/inset/fill/name/priority/preserve_silos）与安装孔（`board.mounting_holes`：x/y/diameter/plated）”。`wishboard lceda build`（MCP `lceda.build`）接受内置 `minimal_blinky` 或外部 `--ir 文件` / `ir` 对象，写前统一 `validate_ir`，把 IR 写成真实工程并在写后强校验对账；内置 `minimal_blinky` 仅作最小示例（J1 2P 排针 + C1 100nF + R1 1kΩ + D1 LED，3 网络；简单测试电路，`blocks=[]`）：

1. **原理图写入**：先放 A4 图纸模板（系统库 `Drawing-Symbol_A4`，`ELIB_SymbolType.DRAWING`，经 `sch_SourcePrimitiveComponent.add` 放置；模板默认占用位号 `U1`，驱动随即 `sch_SourcePrimitiveComponent.update(... designator:'SHEET')` 改为专用隐藏位号，避免与真实器件 `U1` 冲突），写标题栏版本/尺寸；再 `projectId = getCurrentProjectInfo().uuid`；`libraryUuid = lib_LibrariesList.getSystemLibraryUuid()`；`lib_Device.searchByProperties({supplierId})` 后按 `name === library_name` 精确匹配（同料号存在多候选，如 C124375），再 `sch_SourcePrimitiveComponent.add`；随后 `get` 回读引脚坐标与 `pinId`，`updateAttribute` 调整参考号/型号文字位置；`sch_SourcePrimitiveText.add` 写元件值/轻量说明文字；仅当 IR 提供非空 `blocks`（复杂页/多接口页）时，才用 `sch_SourcePrimitiveRectangle.add` 画功能块蓝色外框、`sch_PrimitiveText.create` 写紫色 `#9900FF` 粗体块标题（失败回退 `sch_SourcePrimitiveText.add`），简单测试电路保持自然留白、不强行分块；IR 中 `no_connects` 列出的未用引脚用 `sch_SourcePin.setNoConnect` 显式标红 X（是否存在于库器件由驱动回读引脚表拦截）。
2. **导线规范（实测）**：`sch_SourcePrimitiveWire.add` 每次调用产生独立导线组，**跨组端点相接不会自动并网**（T 型/拐角/延长线都会变成悬空网络），且**器件引脚必须落在某条导线组的端点上**（落在折线中间拐点不算连接）。按真实工程师画法：每块功能单独成形，用短导线 + 就近 VCC/GND 电源符号；**单段导线直接接「引脚 ↔ 电源符号锚点 / 另一引脚」时不传 `net`**（图上不重复显示网络名，网络由电源符号/引脚给出；实测可正确生成 VCC/GND 网表）；只有局部信号网络（如 `LED_A`）在导线上显式写一次 `net`。确有跨组 T 接时才需两段显式写同一 `net`。写后等 `waitForPersistReady` 再留 ~1.2s，让网表/ERC 刷新。
3. **写后强对账**：先用回读的 `pinId` 引脚表核对每个真实库引脚都有明确去向（在 `nets` 或在 `no_connects`，否则直接抛 `DriverError` 且不导入 PCB）；再 `sch_Drc.check`（errors 必须为 0；库默认属性会产生 1 条 `ATTRMATCHCODE` warning，属非阻塞提示）并读 Protel2 网表，与 IR `nets` 逐网络逐引脚比对；不一致直接抛 `DriverError`，绝不导入 PCB。写前的 `pre_build` 检查点可回滚。PCB 焊盘对账时，显式 NC 引脚的 IR 空网络与 PCB 焊盘空网络 `""` 按同一语义比较。
4. **PCB 导入与布局**：打开并 `activateDocument` 目标 PCB → `pcb_Document.importChanges(undefined, true)` → 回读器件并按位号核对 → 在 `BOARD_OUTLINE`（layer 11）画板框：矩形/圆角矩形用 `eda.pcb_MathPolygon.createPolygon(['R', x, y, w, h, 0, radius])`（`(x,y)` 为左上角，向下延伸 `height`，单位 mil），任意多边形用点路径 `[x0,y0,'L',x1,y1,...,x0,y0]`（世界坐标 Y 向上）→ `pcb_PrimitiveComponent.modify(id, {x, y, rotation})` 摆放（mil、旋转逆时针）→ 可选 `board.mounting_holes` 用 `pcb_PrimitivePad.create` 生成 NPTH/PTH 孔（`padNumber` 用单空格 `' '`，空字符串会触发 EDA JS 异常）→ 可选 `board.copper_pours` 用 `pcb_PrimitivePour.create(net, layer, 内缩多边形, fill, preserveSilos, name, priority, lineWidth, lock)` 建铜区，随后必须 `pcb_PrimitivePour.rebuildAllCopperRegions()` 重建并回读 `pours/poured_count` → `getAllPinsByPrimitiveId` 读焊盘，逐引脚核对 `位号-引脚号 → net` 与 PCB Protel2 网表。
5. **实测指标（`minimal_blinky`，800×400mil 板框）**：4 器件 / 3 网络；ERC 0 errors / 1 warning（`ATTRMATCHCODE`）；原理图与 PCB 网表均与 IR 3↔3 完全一致；`lceda autoroute` ULTRA_FAST **809ms pass**：飞线 5→0、16 段走线（10–16mil）、2 过孔、总长 1034.28mil、`checkDetailed` DRC 0 错；`wishboard qa report` 的 D3 为 pass。原理图为 A4 图框 + 标题栏（版本 V1.0 / 尺寸 A4），J1 输入（排针单独放一侧）、C1 去耦、R1+D1 LED 按自然留白排布，简单测试电路不画块框/大标题，仅保留轻量文字说明；电源符号就近放置、信号 `LED_A` 只标一次，导线不重复显示 VCC/GND；复杂页可选 `blocks` 块框/标题与 `no_connects` 显式 NC，规范见 `skill/references/schematic-playbook.md`。产物：`artifacts/circuit_ir.json`、`build.json`、`gerber.zip`、`bom.csv`、`pick_and_place.csv`、`schematic.png`、`pcb_autoroute.png`。
6. **v0 边界**：支持空骨架 + 单页原理图 + 任意通过 `validate_ir` 的 IR（CLI `--ir board.json` / MCP `lceda.build` 的 `ir` 对象；内置仅 `minimal_blinky` 作最小示例）；布局使用 IR 中的确定性坐标（`PCB_Document.autoLayout` 尚未纳入驱动）；`build` 已支持整板覆铜（`copper_pours`）与非金属化/金属化安装孔（`mounting_holes`），但热焊盘（thermal relief）尚未进 IR、示范板由 `postroute_polish.py` 通过 primitive async `setState_HeatWelding` 设置；多页、自动布局策略、fiducials/拼板留待后续。IR 结构与校验已为后续“功能积木 + 布局积木”预留组合位。

### 第二块验证板示范（`usb_c_3v3_breakout` · 外部 IR）

`examples/usb_c_3v3_breakout/` 把外部 IR 端到端链路固化成可复现示范：USB-C 16P 受电（CC 5.1k×2、外壳 `J1-1..4` 接 GND、未用 6 信号脚显式 NC）→ 10uF+100nF 输入滤波 → XC6206 3.3V LDO → 10uF+100nF 输出滤波 → LED（1k 限流）+ 10k 上拉轻触按键 + 1×3P 排针（3V3/GND/BTN）；**按内容收紧的圆角矩形板框**（`x30..1485, y+50..-990`，1455×1040mil≈37.0×26.4mm，四角 `radius=50mil`≈1.27mm）、13 器件、7 网络；`board.copper_pours` 为底层整面 GND（layer 2，inset 10，solid，`GND_BOTTOM`），顶层不铺铜保持走线/丝印可读；`board.mounting_holes` 为底部两个 M2 NPTH 孔（直径 87mil，`(110,-890)`/`(1360,-890)`）。A4 原理图按功能分 3 块（USB-C 5V 输入与 CC 识别 / 3.3V LDO 稳压与输出滤波 / 指示灯·按键·排针），图框/标题栏完整；PCB 上 `J1` `rotation=180` 使 USB-C 开口朝板上边/板外，板框上边 `y=+50mil` 完整包住连接器本体（前端距板边约 14.45mil，不出板）。v4 布局把主链拉成 `y=-460` 水平中轴：`C1(500)→C2(590)→U1(716)→C4(840)→C3(932)→R3(1055)→D1(1210)`，`R4(1060,-620)` 在 `SW1(1060,-800)` 正上方（按键模块以 `x=1060` 居中），`R1/R2` 在 `y=-390`（距 J1 约 48mil）并按真实 CC 引脚对位：`R2(CC2,x=236)` 对 `J1-B5(211.1)`、`R1(CC1,x=320)` 对 `J1-A5(329.21)`，CC 全部顶层直连不交叉换层；全板 13 个封装外廓零重叠，邻件间隙 26–43mil，其中 `C2-U1 42.9mil`、`U1-C4 40.9mil` ≈1mm 返修通道，`R1/R2` 间 32mil；左下空白区保留板名/功能丝印，与右下按键形成对角平衡。仓库提交 `board_ir.json`、`gen_board_ir.py`、`postroute_polish.py` 与说明；生成物不入库，最终工程/预览同步在全新目录 `exports/usb_c_3v3_breakout_v4/`（旧 `exports/usb_c_3v3_breakout/` 已作废；全新路径避免 EDA 旧标签回写混合 UUID）。

- **实测（4.1.128，2026-12-22，全新隔离 home23，v4 布局 + 底层 GND 覆铜 + 安装孔 + 热焊盘）**：`build` 全引脚去向校验通过，ERC `0 errors / 0 warnings`，网表 `7↔7`、`0 mismatch`，板框回读 `shape=rounded_rect`，底层覆铜 1 个（`GND_BOTTOM`, layer 2，`poured_count=1`），安装孔 2 个（直径 87mil NPTH），布线前 DRC 仅 7 个 `Connection Error`；第 1 次 `autoroute --mode keep`（后处理前）为 **`partial`**（1628ms，飞线 24→1 仅 `VBUS_5V`，`tracks=102`、过孔 3、总长 5161.66mil、线宽 10–24mil，DRC 2 项含槽孔间距与未连接；CC1/CC2 已顶层直连，`USB_CC1 103.32mil`、`USB_CC2 109.90mil`）；`postroute_polish.py` 幂等重写：删全部自动/旧 `GND`+`VBUS_5V` 铜，VBUS 全顶层 24mil（`B4A9` 从 `185.5` 下到 `y=-458`→45°→`(205,-477.5)`→沿 R2/R1 下方到 `(378.13,-477.5)`→45°汇到 `(435,-420.63)`；`A4B9` 从 `374.49` 下到 `y=-360.12`→45°汇到同点→水平入 `C1 pad1`，再 `C1→C2→U1 pin3`），R1/R2 底部 GND 焊盘 `(236,-419.66)`/`(320,-419.66)` 用 16mil 短线共享中间过孔 `(278,-419.66)`（12/24mil）入底层地，其余 SMD GND 焊盘 16mil 短桩 + 12/24mil 过孔入底层地，USB-C 后侧两个外壳槽孔底层补线，8 个 GND 通孔焊盘用 primitive async `setState_HeatWelding({connectionMethod:'Divergent', divergenceSpacing:10, divergenceLineWidth:8, divergenceAngle:45})` 设热焊盘并回读 8 个 `Divergent`，位号（R1 移 `(320,-530)`、R2 移 `(236,-530)`）/极性/板名丝印统一避让；**polish 后不再二次 autoroute**（实测二次 keep 会多写 56 根 GND/VBUS 线，总长升到 6380.35mil），改用只读 `lceda measure` 得 **`pass` 快照**：飞线 0、7/7 网络有长度、过孔 10、导线 68、总长 3770.54mil、线宽 10–24mil、`checkDetailed` DRC `passed` 0 错、非 incomplete；`lceda evidence` ERC `0/0`、DRC 0、网表 `7↔7` 0 不符；导出 8 个文件，干净工程在 `exports/usb_c_3v3_breakout_v4/WishBoard/WishBoard.eprj3`（1 board/1 schematic/1 sheet/1 pcb，文件内部 UUID 与索引一致）。
- **限界沉淀**：① `validate_ir` 支持矩形/圆角/多边形点内校验与覆铜/安装孔参数校验，但仍只检查器件 anchor 在板框内，不检查旋转后外廓重叠或丝印文字越界（也不检查圆角弧线是否切到外廓）；须在布局后解析 `.epcb2` 世界 bbox 做“两两重叠=0 + 邻件留 SMT/返修通道（≥20mil，返修区≥40mil 目标）”检查并放大看 `pcb.png`；② 官方极速引擎不保证多焊盘连接器同网络全部连通（本板首轮漏连 VBUS、并撞连接器 `Slot Region` 禁布），必须读飞线/DRC + 放大看图后人工改线；官方结果只作信号候选，GND 用底层整面覆铜 + 短桩过孔更稳，VBUS 长 U 形若走底层会切割地平面并碰撞 `R1/R2` 地过孔，故本板 VBUS 全顶层；③ 开关中心没有铜/禁布对象，顶层走线穿过 `SW1` 本体时 DRC 仍可能 0 错，需放大看图发现；④ 4.1.128 对 `rotation=180` 的器件（`D1`、`J1`）位号仍渲染倒置，当前隐藏属性并叠正立字符串；`Designator` 原点 `LEFT_BOTTOM`（x 是左边界），靠板边/过孔放置要留余量；⑤ 覆铜 API 与热焊盘 API 持久性：`pcb_PrimitivePour.create` + `rebuildAllCopperRegions()` 可用；`PrimitivePad.modify({heatWelding})` 接受但不落盘，必须用 `toAsync().setState_HeatWelding(...)` + `await done()` 再回读；安装孔 `padNumber=''` 会触发 EDA JS `Cannot read properties of null (reading 'map')`，用单空格 `' '`；⑥ 双面实心 GND 会让预览整板发红、顶层走线不可读，本板只铺底层；⑦ 灵活板框：“灵活”不等于异形，示范板最终用收紧圆角矩形（`radius=50mil`，弧线不切 J1 角部），多边形仅留给真实结构限位/外壳避让；⑧ 本板低密度 0805/SOT-23 + 模块原型暂不加 fiducials（占用版面无必要，`MARK_POINT` 未实测），批量 SMT 时再补；⑨ 手工铜完成后不能再用 `autoroute --mode keep` 刷新状态（引擎会把成稿当未完成而写回冗余铜），应使用只读 `wishboard lceda measure`（`artifacts/route_measure.json`）；⑩ 交付给用户打开的新版本工程必须复制到全新导出目录，不能覆盖用户 EDA 仍打开的旧路径，否则旧内存会用旧 UUID 回写出 board/schematic/PCB 混合的坏工程（本版改为 `exports/usb_c_3v3_breakout_v4/` 并校验 `.eprj3` 仅一套 active UUID）；⑪ 焊接/SMT 工艺基线（间距、混装顺序、热焊盘、细间距钢网/阻焊桥、同向极性）已写入 `skill/references/pcb-playbook.md` 与 `checklists.md`。详细步骤与实测数据见 `examples/usb_c_3v3_breakout/README.md`。

### 里程碑与自动动作

每个里程碑结束时引擎自动做三件事，不依赖模型自觉：

| 动作 | 内容 |
|---|---|
| 检查点 | 工程快照 + git 提交，可随时回滚到任一时间点 |
| 旁观推送 | 截取当前渲染图、更新动作流与指标（器件数、网络数、DRC 剩余、预估成本） |
| 看门狗校验 | 对象数量回读、ERC/DRC、网表比对；有退化在时间线上标红 |

里程碑：`spec_confirmed` → `schematic_built` → `erc_clean` → `pcb_placed` → `routed` → `drc_clean` → `exported` → `verified`。

## 3. 旁观模式

| 组成 | 说明 |
|---|---|
| 实时画面 | 驱动**可见的**嘉立创 EDA 窗口（不用 headless），用户在编辑器里直接看器件、导线、覆铜实时出现 |
| 动作字幕 | 侧车在工具调用外套一层遥测，把每一步翻译成人话推给时间线 |
| 驾驶舱面板 | 本地网页：任务书与阶段、动作流、阶段截图、检查点时间线、实时指标 |
| 干预按钮 | 暂停（原子操作结束后停）、接管（用户直接在 GUI 动手，AI 让出控制）、回滚（回到任一检查点）、继续 |
| 黑匣子 | 全部工具调用、返回、截图、检查点入库，可回放，也是演示视频素材 |

遥测事件建议字段：`{ts, run_id, stage, kind: tool_call|tool_result|checkpoint|verify|screenshot|note, tool, args_summary, result_summary, ok, duration_ms, artifacts[]}`。

## 4. 安全网（不限权限，靠恢复力）

| 手段 | 说明 |
|---|---|
| 检查点与回滚 | `.eprj3` 是纯文本，git 可逐行 diff；改坏回滚成本极低。回滚前先关闭本次运行的 headless 会话（`wishboard rollback` / `drive.rollback` 自动处理），再还原磁盘并 `lceda init` 重开，避免编辑器双向同步覆盖回滚结果 |
| 旁路看门狗 | 独立守护进程周期性抽样对象数量、DRC 状态、飞线、工程文件完整性；模型忘了校验也能被发现 |
| 施工纪律 | 常驻写在 `skill/SKILL.md`：运行时 `doc api` 查签名、写后等屏障、`invoke` 分批 20–25 个、大代码走 `--code-file`、顶层 `return`、检查 `value`、只关自己的会话；画法技巧按阶段加载 `skill/references/`（`schematic-playbook.md`、`pcb-playbook.md`、`autoroute-spec.md`、`checklists.md`），直接写 Source API / 排查异常时再按需读 `lceda-api-notes.md`；规范只写通用规则，单板调试坐标/实测数据留在 docs 与 example README，避免污染主提示 |
| 自动布线规范 | `autoroute-spec.md`：官方极速引擎只作候选生成器；统一由 `driver.autoroute` 调用：激活 PCB → 记录飞线/网络/过孔基线 → 启用信号层 V/H 分配 + 网络类线宽（默认 5V=24/3V3=16/GND=16/信号=10 mil）→ `startAutoRouting(ULTRA_FAST)` → 轮询 `getAutoJobStatus`（停滞/超时 `cancelAutoJob`，取消即丢弃几何）→ 等 1.2s → 量测飞线/DRC/网络长度/过孔/线宽/日志 → `pass/partial/failed` 分级与回退 |
| 渲染图自检 | `lceda export` 通过 `sys_FileSystem.saveFileToFileSystem` 无对话框导出 `pcb.png` / `schematic.png`（同步到 `screenshots/`），智能体与驾驶舱都能实际看图；数值与视觉双重检查 |
| 失败降级 | 连续修不好不硬停，在时间线提示并给选项：回退检查点 / 换策略重试 / 人工接管 |
| 工作区隔离 | 独立 headless 会话与工作副本上跑，不干扰用户已打开的窗口与工程；建工程用工作区最小 `.eprj3` 骨架 + `open --path`，不调用会写全局工程目录的 `createProject` |

## 5. 提问与规格（以效果为准）

- **不设题数上限，设充分性门**：A 类必答项（会改变拓扑、选型、机械兼容、成本或验收的未知项）必须全部有答案或明确接受默认值、规则冲突清零、可行性定级完成，才允许生成。
- **决策卡**：一次性列出 A 类未知项（选项、取舍、推荐、影响说明）；用户答完后引擎复查，只追问新暴露的项。
- B 类（有合理默认）写进需求确认单供覆盖；C 类（纯实现细节）不问。

## 6. 知识库：参考工法，不是闸门

- 功能积木（参数化电路 + 端口 + 物料约束）与布局积木（区域、靠边、净空、坐标朝向）分开、独立版本、互相绑定。
- 每块积木带来源、许可、验证等级 L1/L2/L3、自检用例。
- **AI 可选参考以降低出错率，也允许超出积木自由发挥**；积木库是拓展方向，首发只内置撑起英雄案例的少量积木。
- 规范的落位分四层：行为纪律 → `skill/SKILL.md`；画法技巧 → `skill/references/`（API 行为备忘 `lceda-api-notes.md` 仅按需加载）；硬规则 → `kb/rules.json` + `wishboard/qa.py`（`check_type`: `auto` 离线判定 / `lceda` 需回读 EDA / `manual` 人工留档）；已验证范例 → `kb/registry.json`、`examples/`、`docs/`。平台 API 签名不落库，运行时查 `doc api`。

## 6.1 校验证据与 D 系列检查

D1–D5 的判定依据是运行目录下的 `verification.json`（D3 由 `wishboard lceda evidence` / MCP `lceda.evidence` 自动采集；D1/D2/D4/D5 核对后用 `qa.record` 或 `wishboard qa record evidence.json` 写入，深合并、可分批）：

| 规则 | 判定 | 证据字段 |
|---|---|---|
| D1 电路 | 规格驱动最小规则集：USB-C 受电→CC 5.1k 下拉；锂电→充电管理；I2C 外设→上拉且地址无冲突 | `board.usb_cc_pulldown_5k1` / `board.lipo_charger_present` / `board.i2c_pullups_present` / `board.i2c_address_conflict` |
| D2 PCB | 连接器靠边、去耦就近、线宽分级；按 spec 追加安装孔数量、无线模组天线净空、外形不超尺寸上限 | `board.connectors_on_edge` / `board.decoupling_near_pins` / `board.trace_widths_ok` / `board.mounting_holes` / `board.antenna_keepout` / `board.outline_mm` |
| D3 可制造 | ERC 0 错（verbose 按 `type` 过滤 fatalError/error）、PCB DRC 0 错且无 incomplete（`checkDetailed`）、网表一致（`sch_nets == pcb_nets > 0` 且 `mismatches == 0`，Protel2 网表比对） | `erc.errors` / `drc.errors`（含 `drc.incomplete`）/ `netlist.*` |
| D4 可采购 | 全为可购立创料号、无缺货、有替代料、成本不超预算（预算缺省取 spec 档位） | `bom.*` |
| D5 实物 | 实板点亮人工留档（`manual`，缺省 warn 不阻塞下单；记为 fail 则阻塞） | `bringup.lit` / `bringup.note` |

另：`wishboard lceda autoroute` 会把自动布线摘要写入 `verification.json.autoroute`（`status=pass/partial/failed`、飞线前后、DRC 错数、过孔数、线宽、检查点、截图路径），完整测量在 `artifacts/autoroute.json`；它作为过程证据，不替代 D3。`wishboard lceda measure` 是只读量测（不启动自动布线、不改铜），用于人工后处理后的最终指标，写入 `artifacts/route_measure.json`（`mode=measure_current`、`read_only=true`）。

证据缺失给 `warn`、不假装通过；证据不达标给 `fail`。QA 报告同时在 Q1–Q6 与 D1–D5 基础上给出 `order_ready`（定级 A、Q1–Q6 与 D1–D4 全 pass、D5 非 fail）。D1/D2 是规格驱动的最小可判定集，电路正确性的长尾仍需对照手册/参考设计核对。

## 7. 质量五维

1. 一次通过：ERC/DRC 0 错，修复轮次 ≤1；
2. 电路正确：对照手册/参考设计，电源、电平、地址规则通过；
3. 原理图可读：功能分区、网络标签规范、位号规范、图框信息；
4. PCB 体面：连接器靠边、安装孔、天线净空、去耦就近、线宽分级、丝印清晰；
5. 可下单可点亮：BOM 料号可查、替代料、下单清单齐全、英雄板实板点亮。

## 8. 工具面

- **透传**：官方 `lceda-pro --mcp` 只暴露 3 个元工具（`help` / `discover` / `call`），宿主先 discover 再 call，编辑器工具原样交给模型；
- **EDA 托管驱动层（WishBoard 侧车）**：`lceda.init`、`lceda.build`、`lceda.tree`、`lceda.evidence`、`lceda.export`、`lceda.autoroute`、`lceda.close`；
- **驾驶层**：`drive.checkpoint`、`drive.rollback`、`drive.narrate`、`drive.status`、`drive.pause`、`drive.set_grade`；
- **质量与交付层**：`qa.verify`、`qa.record`、`qa.diff`、`qa.export`；
- **知识库与规格**：`kb.blocks`、`kb.rules`、`spec.card`。

## 9. 接入拓扑

1. **双 MCP 并列（v0.1 默认）**：宿主同时连接官方 `lceda-pro --mcp stdio`（手脚）与 `wishboard --mcp stdio`（侧车），见根目录 `.mcp.json` 与 `configs/mcp/`；
2. **聚合入口（规划中）**：宿主只连 WishBoard MCP，由它透传官方工具并叠加观测/QA 工具；
3. **本地 HTTP（规划中）**：`lceda-pro --mcp http --port 3030 --token …` 供远程/浏览器端 Agent 使用；仅绑 `127.0.0.1` 并带 token。

## 10. 模块映射（v0.1）

| 设计概念 | 实现位置 |
|---|---|
| lceda-pro 驱动（Envelope / 业务失败检查） | `wishboard/lceda.py` |
| 最小电路 IR、外部 IR 文件加载/校验与内置 `minimal_blinky`（支持复杂页可选 `blocks` / 显式 NC `no_connects`；最小演示自身不分块） | `wishboard/circuit.py` |
| 参考工程校准（立创·Candis-ESP32S31 开发板实测指标与可迁移工法） | `skill/references/pcb-playbook.md` §0 |
| 托管编排驱动（IR 写入/对账/骨架工程/就绪/激活/解析/取证/导出/自动布线量化/服务函数） | `wishboard/driver.py` |
| 运行状态、事件时间线、暂停标记 | `wishboard/runstore.py` |
| 检查点快照 / 回滚 / 哈希校验 | `wishboard/checkpoint.py` |
| 看门狗（可注入 EDA 探针） | `wishboard/watchdog.py` |
| BoardSpec、A 类字段、冲突规则、决策卡 | `wishboard/spec.py` |
| QA 报告（Q1–Q6 + D1–D5 证据检查）、证据记录、检查点 diff、交付打包 | `wishboard/qa.py` + `kb/rules.json` + `kb/verification.example.json` |
| 参考工法库与规则加载 | `wishboard/kb.py` + `kb/*.json` |
| 施工规范：常驻纪律 + 分阶段手册 + 自动布线规范 + 阶段清单/证据字段 + 按需 API 行为备忘 | `skill/SKILL.md` + `skill/references/{schematic-playbook,pcb-playbook,autoroute-spec,checklists,lceda-api-notes}.md` |
| MCP 侧车（drive.* / lceda.* / qa.* / kb.* / spec.card） | `wishboard/mcp_server.py` |
| 旁观驾驶舱（本地网页 + SSE） | `wishboard/dashboard.py` |
| CLI 入口 | `wishboard/cli.py` |
