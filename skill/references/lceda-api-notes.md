# 嘉立创 EDA API 行为备忘（lceda-api-notes）

> **什么时候读**：只有要直接用 `lceda-pro invoke` 写 Source API，或排查 EDA 行为异常时才读本册。
> **怎么用**：这里记的是 4.1.128 上观察到的**行为与坑**，不是可照抄的调用签名；所有类名、方法名、参数顺序和枚举先跑 `lceda-pro doc api` / `lceda-pro doc format` 现查。能用 WishBoard IR/驱动完成的操作，不要手写 JS。
> **案例数据不在这里**：示范板的坐标、实测数值和复现脚本见 `examples/usb_c_3v3_breakout/README.md`。

## 1. `invoke` 与写后屏障

- `invoke` 的 JS 代码必须**顶层 `return`**；用 async IIFE 当表达式会拿到空 `value`。
- 返回值 `ok:true` 只代表 JS 执行完，业务结果必须读 `value`，失败读错误原文再改。
- 单次写入分批 20–25 个对象；大段代码写成文件走 `--code-file`。
- 读网表 / DRC 前等 `waitForAllDocsConsistent()`；需要落盘时再等 `waitForPersistReady()`；写后/导出前留约 1.2s 让画布稳定。
- 一次只修一类错误；连续两次修不好就回滚到最近检查点、换策略或请用户接管。

## 2. 原理图 Source API

- **读网表前先激活原理图页**并等文档就绪；PCB 激活时用 `SCH_Netlist` 读 Protel2 网表可能返回空串，失败时改用 `SCH_ManufactureData` 的网表文件接口兜底（具体方法用 `doc api` 查）。
- **立创料号匹配**：同一料号搜索可能返回多个候选，必须按库内名称精确匹配后再放置；不传自定义属性可保留库默认值/名称，随意覆盖可能带来 `ATTRMATCHCODE` 警告。
- **图纸与标题栏**：A4 图纸符号放置后默认占用位号 `U1`，会与真实器件重名导致重复位号；驱动已改为 `SHEET` 并隐藏。写标题栏时 `Version` / `Page Size` 等字段若同时打开标题和值显示，会在图框外多渲染一行杂字，两个显示开关都应关掉；模板没有预置位置的字段（如 `Name`）不要赋值，否则会掉到图框外。
- **导线组**：每次调 `SCH_SourcePrimitiveWire` 的 add 是独立导线组；不同组只在几何端点相接不会自动并网，T 型连接要给两段显式传同一 `net`。引脚必须落在导线组端点，落在折线中间或拐点不算连接（曾导致网表缺引脚）。
- **网络名显示**：只有传 `net` 才会在导线上写网络名（取首段中点，竖线会旋转 90°）。单段连续折线直接连「引脚↔电源符号锚点」或「引脚↔引脚」时不要把 `net` 当必填文案传，图上不重复文字且网表仍正确；跨导线组 T 接或局部信号才显式传一次。
- **电源符号**：`addNetFlag` 的锚点就是连接点，放在短导线末端，不要穿过器件符号；枚举写全称（如 `ESCH_SourcePrimitiveComponentNetFlagType.POWER` / `.GROUND`）。
- **未用引脚**：`SCH_SourcePin.setNoConnect`（4.1.116+，beta）可用；先从 `getAllPinsByPrimitiveId()` 读回每脚 `pinId`（形如 `<图元ID>-<引脚后缀>`），设置后渲染红 X 且不再算悬空。
- **引脚坐标**：一律用回读接口获取，不自行推算。
- **分块与文字**：块框用 `sch_SourcePrimitiveRectangle.add`（`x/y` 为左下角、`y` 向上，渲染为蓝色细框）；块标题用旧图元文字接口 `sch_PrimitiveText.create`（支持颜色/字号/加粗，左对齐传 `alignMode=1`），`sch_SourcePrimitiveText.add` 仅作回退；属性文字压符号时用组件 `updateAttribute` 改绝对 `x/y`。
- **PNG 导出**：激活原理图页后取 PNG，再统一用 `sys_FileSystem.saveFileToFileSystem(绝对路径, File)`（父目录先建）；**不要用 `saveFile`，它会弹保存对话框**。
- **已知导出差异（4.1.128）**：同一 headless 会话写入后立即导出通常是完整 A4（含图框）；关闭重开工程后再导出可能得到不含图框的裁切图，而 `.esch2` 中模板组件与标题栏仍在。看到裁切图先核对模板组件，别直接判「没放图纸」；需要完整图时在同一会话写入后导出，或重写图纸/标题栏后再导出。

## 3. PCB Source API

- **板框**：必须建在 `BOARD_OUTLINE` 层（layer 11）且闭合；`PCB_PrimitiveLine.create` 不支持板框，要用该层上的闭合 `PCB_PrimitivePolyline`。没有闭合板框时自动布线会直接 `AUTO_ROUTE_FAILED`。矩形/圆角矩形与任意简单多边形都可经 `pcb_MathPolygon.createPolygon` 生成；单位 mil，圆角矩形的 `(x,y)` 是左上角并向下延伸，任意多边形顶点直接写世界坐标（Y 向上，与器件同系，无需翻转）。具体参数顺序查 `doc api`。
- **安装孔**：创建焊盘的 `padNumber` 用单空格 `' '`；空字符串会在 EDA JS 内抛空引用异常，非空位号会在孔内显示字样。
- **器件摆放**：`PCB_PrimitiveComponent.modify` 可改坐标/旋转（逆时针角度，mil）；旋转后焊盘坐标和网络归属都变，必须回读 `getAllPinsByPrimitiveId` 并核对封装世界 bbox。`PCB_Document.autoLayout` 存在但未纳入驱动实测，使用前先验证。
- **连接器朝向**：旋转/导入后读回焊盘与封装外廓的世界坐标，并放大看导出 `pcb.png`，确认本体完全在板框内、开口朝板外；不要只看封装原点。
- **覆铜**：用 `pcb_PrimitivePour.create` 创建后必须调 `rebuildAllCopperRegions()` 并回读 `pours/poured_count` 再做 DRC。低密度双面板默认底层整面 GND + 顶层走线；顶层+底层都铺实心 GND 会让预览整板发红、顶层走线不可读；必须双面地时先确认预览可读并留 stitching。
- **热焊盘**：用 `modify` 传 `heatWelding` 对象会被接受但**不持久化字段**。正确方式是取 primitive 的 async 句柄（`toAsync()`），用其状态设置接口设 `Divergent` 热焊盘并 `await done()`，再回读确认；具体字段名与签名查 `doc api`。
- **旋转 180° 的位号**：`rotation=180` 的器件，其 `Designator` 属性即使改 rotation 或回读正常，4.1.128 渲染仍倒置；示范做法是隐藏该属性，再用丝印层字符串（`pcb_PrimitiveString`，`layer=3`）在轮廓外写正立位号（见 `postroute_polish.py`）。
- **位号坐标语义**：`Designator` 属性 `origin=LEFT_BOTTOM`，`x` 是文字左边界、`y` 是底部；放置时按文字宽度留右侧余量并放大看图，其他位号可用 `pcb_PrimitiveAttribute.modify` 挪位。
- **DRC 结果**：优先 `PCB_Drc.checkDetailed`（`includeGroups` 打开）返回 `state / totalCount / failedItems / violations / groups`；`failedItems > 0` 表示结果不完整，抛 `INCOMPLETE_RESULT` 必须按未通过处理（驱动会降级取 `getDrcResult()` 并标 `incomplete=true`）。不要用旧式严格布尔 `check(...)` 臆断通过。
- **自动布线**：`startAutoRouting` 返回 jobId 只代表入队，之后轮询 `getAutoJobStatus`；超时/停滞调用 `cancelAutoJob`，取消会丢弃本次几何。作业完成后等 1.2s 再量测。`ULTRA_FAST` 忽略 `RoutingNets / cornerStyle / ignoreNets / layers` 等顶层字段，网络由 `engineConfig.classes` 与 `skipNets` 控制；`KEEP` 保留已有铜，`REMOVE` 推倒重布。调用与判定统一走 `wishboard lceda autoroute` / `wishboard lceda measure`，不要手写零散参数直调。
- **导出取文件**：所有 PNG/PDF/STEP/网表落盘统一用 `sys_FileSystem.saveFileToFileSystem`（父目录先建）；`saveFile` 会弹保存框。Gerber 取回的是无扩展名 zip，保存时命名 `.zip`；默认交互式 BOM 体积很大，非必要不导。BOM 与坐标文件是带 BOM 的 UTF-16LE 制表符文本，不是普通逗号 CSV（`bom_summary.json` 已解析）。
- **工程落盘与 git**：EDA 以整个 `.eprj3` 文件夹工程为读写单位，不要只搬单个 `.epcb2` 或 `.esch2`；交付给用户打开前先关闭侧车会话，再复制整个工程到全新目录，避免与用户已打开的旧工程互相回写。