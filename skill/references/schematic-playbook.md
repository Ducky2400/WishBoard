# 原理图施工手册（schematic playbook）

进入 **原理图阶段** 前读取本册；它只讲「怎么画、怎么少犯错」，命令签名与文件格式一律以当前版本的 `lceda-pro doc api` / `lceda-pro doc format` 为准，不要凭记忆写。

## 1. 动笔前（5 分钟省 1 小时）

- 用 `doc api` / `doc format` 确认当前版本原理图 Source API 的类名与方法；不要沿用旧版本的调用写法。
- 从 BoardSpec 导出三张清单：**器件清单**（位号、型号、封装）、**网络清单**（电源树、总线、对外接口）、**约束清单**（尺寸上限、安装方式、成本上限）。
- 逐个 IC 打开数据手册核对：引脚定义与复用、供电范围、典型应用电路、上拉/下拉要求、未用引脚处理方式、封装焊盘尺寸。
- 先定网络命名表并全程复用，避免同网异名：

| 类别 | 命名示例 |
|---|---|
| 电源 | `VBUS_5V`、`3V3`、`GND`、`BAT_P` |
| 总线 | `I2C_SDA`、`I2C_SCL`、`UART_TX`、`UART_RX` |
| 控制 | `MCU_EN`、`BOOT`、`LED_STATUS`、`KEY1` |
| 模拟/其他 | `ADC_LIGHT`、`BUZZER_P` |

- 分配位号段：`U` 芯片/模组、`J` 连接器、`SW` 按键、`R/C/L/D/Q/FB` 常规、`TP` 测试点、`Y` 晶振。位号唯一、不复用。

## 2. 版面与可读性

- 按信号流分区，从左到右：**电源输入/保护 → 稳压/充电 → 主控 → 外设/传感器 → 接口与调试**。
- **分块外框是可选工法，按页面复杂度和功能分区决定**：参考立创·Candis-ESP32S31 开发板（9 页 A4、47 个蓝色功能块框、105 条注释/标题）是在 292 器件、多电源域/多接口的整板上用；**4 个器件的最小测试电路（`minimal_blinky`）不分块**，按自然留白排布 + 少量文字说明即可。复杂页（多电源域/多接口）或功能分区明显的中等电路（如 `usb_c_3v3_breakout` 13 器件、用户也要求看整体布局）按功能分 2–4 块：用 `blocks` 画蓝色矩形框，块内左上角紫色 `#9900FF` 加粗标题（如“USB-C 5V 输入与 CC 识别”“3.3V LDO 稳压与输出滤波”“指示灯 / 按键 / 排针”）。**分块实操**：块框必须完整包住该块全部器件符号、电源符号及其文字、位号和值；标题/注释与元件留 1–2 格间距；三块可统一顶/底边（如 A4 页 y=330..750、x 30..400 / 415..880 / 895..1140），避开右下标题栏；别硬套 Candis 的高密度分块。导出 PNG 后逐块检查边界没有切字、电源符号文字没越界。
- 每个功能块补文字标注；关键参数把计算写进注释（例如 LDO 功耗 `(Vin − Vout) × Iout`、LED 限流 `(Vcc − Vf) / If`）。但标题与说明文字不能压住电源符号/引脚标签：标题基线至少高于 VCC 标签约 20 个图页单位（参考实现 `title_y = 块顶 - 16`，字号 22）。
- 跨区域连接用**网络标签/端口**，不拉长导线穿越整页；电源用电源符号；同一网络避免出现两种写法（大小写、下划线不一致会被 ERC 视为不同网络）。短导线直接接引脚↔电源符号/另一引脚时不写 `net`，图上不重复显示网络名；只有跨区域局部信号才写一次标签。参考工程 292 个器件仅约 56 个 `Short-Symbol`，平均每页约 6 个，说明“少而准”是正常量级。
- **按功能分页，不挤单页**：一页 1–2 个功能域为宜；参考工程 9 页每页 14–65 个带位号器件（Audio 64 是专用模组页）。经验阈值：单页 > 50 个带位号器件或超过 3 个功能块时优先拆页，用网络标签/端口跨页，而不是缩字硬塞。图框/标题栏写清板名、版本、日期、作者，每页都用 A4 图框。

## 3. 逐块画法与易错点

### 电源入口（典型：USB Type-C 5V 受电）
- CC1、CC2 **各自**通过 5.1kΩ 下拉到 GND（受电端不能共用一颗，也不要省略）；只供电可选用 16P 受电口。
- 16P 受电口的外壳/EH 脚按真实工程规范接 GND（示范：`examples/usb_c_3v3_breakout`，`J1-1..4` 接 GND）；剩余未用信号脚逐个显式标 NC。
- VBUS 放输入滤波（如 100nF + 10µF），按需加自恢复保险丝 / TVS。
- 需要 USB 数据才接 D+/D−；纯供电不必接。

### 稳压（LDO / Buck）
- 输入、输出电容按手册取值并标注耐压；LDO 的 EN 按手册处理（上拉或直连 VIN），散热焊盘接地。
- 估算 LDO 发热：`P = (Vin − Vout) × Iout`；超过 0.3–0.5W 或负载电流大时，重新评估 LDO 还是 Buck。

### 锂电池充电
- 充电 IC 的电流设定电阻、状态指示、输入/输出电容按手册；不用 NTC 时按手册用固定电阻替代，不要悬空。
- 电池座标注极性与型号；充电输入与 USB-C 供电口的关系（能否同时带载）要写清楚。

### 主控模组（如 ESP32-C3-MINI / ESP32-S3）
- 3V3 电源脚放去耦：10µF + 100nF（每个电源脚至少一颗 100nF）。
- EN 脚按官方硬件设计指南配置上拉/RC 复位；启动模式（BOOT/strap）引脚按手册上拉或下拉，不能悬空。
- UART 调试排针标清 TX/RX 与下载方式；模组天线净空留给布局阶段（见 `pcb-playbook.md`）。

### 传感器与 I2C
- I2C 总线（SDA、SCL）各放一颗 4.7kΩ 上拉到 3V3，**整条总线只放一组**，不要每个器件都上拉。
- 确认地址不冲突（例如 SHT3x 常见 0x44/0x45，OLED 常见 0x3C/0x3D，按实物手册核对）；地址脚（ADDR）按需要接固定电平。
- SHT3x 等温湿度传感器远离发热器件：原理图不体现，但布局阶段必须靠近板边通风处。

### 交互器件
- 按键：上拉或下拉明确，不浮空；去抖电容按需。
- LED：每颗串限流电阻并标注计算值；极性标识清楚。
- 蜂鸣器：区分有源/无源；三极管驱动时基极串电阻，感性负载并续流二极管。

### 收尾细节
- 未用引脚按手册标 **NC** 或接固定电平，尤其 CMOS 输入不悬空；未用运放/门电路按手册处理。参考工程 9 页共 **116 个显式 No-Connect**（ESP32-S31 单页 72 个），图上显示红色 X；**不要留空**——空着会被读图者/ERC 当成漏接。在 WishBoard IR 中写 `schematic.no_connects: ["J1-9"]`，驱动调用 `SCH_SourcePin.setNoConnect` 落红 X，并在写前校验引脚存在、未同时接入网络。
- 目标不是“NC 越多越像官方”，而是每个未用引脚都有明确决定：接入网络或显式标 NC；NC 数量异常多时先核对是否漏画功能。引脚密集的符号（如实测 `TYPE-C-31-M-12` 16P）上，NC 红叉可能压到固定引脚号——保留正品库器件与显式 NC，记录为符号观感限界，不为了画面删 NC。
- 预留测试点：`3V3`、`VBUS_5V`、`GND`、`UART_TX`、`EN`。
- 最后通读一遍：网络名一致、位号无重复、每个引脚都有去向；复杂页/启用了分块的页面每块有框有标题且框线包住块内全部符号与文字；未分块的最小测试电路保持自然留白、不出现临时探测器件。

## 4. 写入纪律

- 优先用批量 Source API；单次 `invoke` 分批 20–25 个器件/对象，大段脚本写成文件走 `--code-file`。
- **结构化 IR 优先**：能从零自动画的场景，先形成 `wishboard/circuit.py` 同构的 IR（器件立创料号+库内名称、期望网络表、可选显式 `net` 的导线、电源符号、A4 图纸与标题栏、可选功能块外框/标题 `blocks`、图面注释 `texts`、未用引脚 `no_connects`、属性文字位置、板框/布局），由驱动统一写入并在写后对账；内置最小范式为 `minimal_blinky`（简单测试电路，`blocks=[]`），CLI：`wishboard lceda build --circuit minimal_blinky`；自定义 IR：`wishboard lceda build --ir board.json`（MCP `lceda.build` 传 `ir` 对象），写前先 `validate_ir`，写后仍走全引脚去向强校验、ERC 与原理图/PCB 网表逐项对账。完整外部 IR 示范见 `examples/usb_c_3v3_breakout/`（USB-C 16P + XC6206 LDO + LED/按键/3P 排针，13 器件 / 7 网络，A4 图框标题栏完整、按功能分 3 块）。
- `invoke` 的 JS 代码必须**顶层 `return`**；用 `(async () => { ... })()` 作为表达式会得到空 `value`（实测坑）。
- 写完、读回或跑 ERC 前：先激活原理图页（`dmt_EditorControl.openDocument(pageUuid)` → `waitForDocumentReady(tabId, 30000)`），再 `SCH_Document.waitForAllDocsConsistent()`；需要落盘时再等 `waitForPersistReady`。
- **Source API 写入要点（4.1.128 实测）**：
  - `SCH_SourcePrimitiveComponent.add` 的 `projectId` 取 `DMT_Project.getCurrentProjectInfo().uuid`，`libraryUuid` 取 `LIB_LibrariesList.getSystemLibraryUuid()`，`name` 用 `LIB_Device.searchByProperties({supplierId}, …, 5, 1)` 返回项的 `name`；同一立创料号可能返回多个候选（如 C124375），**必须按库内名称精确匹配**再放置。
  - **图纸与标题栏（4.1.128 实测）**：不要留空图纸。用 `lib_Device.search('Drawing-Symbol_A4', sysLibUuid, undefined, ELIB_SymbolType.DRAWING, 10, 1)` 找到系统库图纸符号，再用 `sch_SourcePrimitiveComponent.add({projectId, schematicName, pageName, libraryUuid, name:'Drawing-Symbol_A4', x:0, y:0})` 放置；**它默认会占用位号 `U1`**，如果板上有真实器件 `U1`（如 LDO）会触发 `DUPLICATE_DESIGNATOR`。放置后必须先调用 `sch_SourcePrimitiveComponent.update({...identity, primitiveId: placedSheet.primitiveId, designator:'SHEET'})` 改名为专用位号（不能传空串，会 `DESIGNATOR_INVALID`），再用 `sch_SourcePrimitiveComponent.updateAttribute({...identity, primitiveId, key:'Designator', keyVisible:false, valueVisible:false})` 隐藏；驱动已固化该顺序并有回归测试。放完等 `dmt_Schematic.getSchematicPageInfo(pageUuid)` 的 `titleBlockData` 非空后，用 `dmt_Schematic.modifySchematicPageTitleBlock(true, patch)` 写标题栏。**坑**：`Version` / `Page Size` 等字段写 `value` 时 `showTitle` 和 `showValue` 都传 `false`——标题栏单元格仍会显示值；若传 `showValue:true`（或 `showTitle:true`）会在图框外多渲染一遍“V1.0 / A4 / Version : …”杂字。`Size` 是写页幅的专用 key（A4=1170×825，单位 10mil）；不要给模板没有预置位置的字段（如 `Name`）赋值，否则会掉到图框外。
  - **人画图布局**：按功能自然留白分区（如 J1 输入 / C1 去耦 / R1+D1 指示灯），横平竖直；每块用短导线 + 就近电源符号，**不要把 VCC/GND 拉成横跨整页的长总线**。连接器可单独放一侧；最小测试电路不画块框，复杂页或功能分区清晰时可启用 `blocks` 分块：外框 `sch_SourcePrimitiveRectangle.add({...identity, x, y, width, height})`（x/y 为左下角、y 向上；无样式参数，渲染为蓝色细边框），块标题用旧图元接口 `sch_PrimitiveText.create(x, y, content, rotation, '#9900FF', 'Arial', 22, true, false, false, 1)`（`alignMode=1` 左对齐；无样式参数的 `sch_SourcePrimitiveText.add` 只能作回退），写完标题后统一等 `waitForPersistReady`。元件值/小注释可用 `sch_SourcePrimitiveText.add({projectId, schematicName, pageName, text, x, y})`；属性文字压到符号时用 `sch_SourcePrimitiveComponent.updateAttribute({...identity, primitiveId, key:'Designator'|'Name', x, y})` 挪开（`x/y` 为图页绝对坐标）。
  - **未用引脚 No-Connect（4.1.128 实测）**：`sch_SourcePin.setNoConnect({...identity, primitiveId, pinId, noConnect:true})` 可用（beta，自 4.1.116），需先从 `getAllPinsByPrimitiveId()` 读回每脚 `pinId`（形如 `<组件图元ID>-<引脚后缀>`）；设置成功后图上渲染红色 X，且网表/ERC 不再把它当悬空。
  - **全引脚去向强校验（驱动层，已实测）**：放完器件后，驱动用回读的 `pinId` 引脚表核对“每个真实库引脚要么在 `nets`，要么在 `no_connects`”；缺一个就在导入 PCB 前抛 `DriverError`，不会靠 ERC 默认宽松规则漏过。测试时用 `J2` 两脚全 NC：`noConnects` 回传 2 个 `noConnect:true`、ERC 0 errors、原理图/PCB 网表一致、图上两脚均显示红 X。
  - **导线跨组并网坑**：`SCH_SourcePrimitiveWire.add` 每次调用是独立导线组，两个组只在端点几何相接不会自动并网（T 型、拐角、延长线都会被 ERC 报悬空）。**引脚必须落在导线组端点上**，落在折线中间途经点/拐点不算连接（实测 C1 引脚落在长折线拐点会导致 Protel2 网表缺 C1）。
  - **网络名显示（实测）**：只有传入 `net` 时才会把网络名写到导线上（位置取首段中点，竖直导线会旋转 90°）。**单段连续折线直接连接「引脚 ↔ 电源符号锚点」或「引脚 ↔ 引脚」时不要传 `net`**：实测网表仍按电源符号/引脚正确并网，且图上不会重复出现 VCC/GND 文字；局部信号网络（如 `LED_A`）才显式写一次 `net`。只有确实需要跨导线组做 T 型连接时，才给两段显式传同一 `net`；能用“分块 + 电源符号”解决的，优先用分块画法。
  - 电源/地符号用 `SCH_SourcePrimitiveComponent.addNetFlag({type, net, x, y, rotation})`，枚举写全称 `ESCH_SourcePrimitiveComponentNetFlagType.POWER` / `.GROUND`；锚点就是连接点，放在短导线末端（如 J1 上方/下方、R1 左侧、D1 右侧下方），不要穿过器件符号。
  - 器件默认属性（不传 `properties`）能保留库自带 Value/Name（如 `1kΩ`、`100nF`）；不要随意覆盖 `Value/Name`，否则可能增加 `ATTRMATCHCODE` 类警告。库默认属性仍可能带 1 条非阻塞 `ATTRMATCHCODE` 警告，按 warning 记录原因即可。
  - 写后等 `waitForPersistReady` 再留约 1.2s；先以**读回引脚坐标 + Protel2 网表逐引脚对账**为准，再看图，不要靠“看起来接上了”。
- **网表必须在激活原理图页后读取**：`SCH_Netlist.getNetlist('Protel2')` 在 PCB 激活时可能返回空字符串（实测）；读取失败时用 `SCH_ManufactureData.getNetlistFile('name','Protel2')` 兜底。
- `invoke` 返回 `ok:true` 只代表 JS 执行完；业务结果看 `value`，失败要读错误原文再改。
- 一次只修一类错误；连续两次修不好就回滚到最近检查点、换策略或请用户接管，不连环盲改。
- 引脚坐标用读回接口（如 `getAllPinsByPrimitiveId()`）获取，不自行推算。

## 5. ERC 与修复顺序

1. 激活每个原理图图页并等待一致后跑 ERC：`SCH_Drc.check(true, false, true)` 返回 `ISCH_DrcError[]`（`type` 为 `fatalError / error / warn`，含 `rule / primitives / net` 等字段）。**按 `type` 过滤**：`fatalError` 与 `error` 计入 `erc.errors`，`warn` 单列 `erc.warnings`；不要直接用严格布尔模式把 warning 当失败。
2. 省事做法：直接运行 `wishboard lceda evidence`（或 MCP `lceda.evidence`），驱动会逐页跑 ERC、写回 D3 证据并落盘 `artifacts/sch_netlist_p*.net`。
3. 按类型归类而不是按顺序盲修：
   - **未连接/单端网络**：查网络标签拼写、端口是否成对；
   - **电源引脚冲突/未驱动**：查电源符号方向、同名电源网络是否短路；
   - **引脚类型冲突**：查输出对输出、电源输入未接电源；
   - **重复位号**、**悬空输入**。
4. 修完等屏障再复跑，直到 **ERC 0 errors**；剩余的 warnings 逐条说明原因或修掉。
5. **导出 PNG 目视自检（必须）**：用 `wishboard lceda export` 生成 `artifacts/schematic.png`（底层：激活原理图页 + `sch_ManufactureData.getPngFile('schematic', {width:1600})` → `sys_FileSystem.saveFileToFileSystem(绝对路径, File)`，父目录先建好，**不要用 `saveFile`，它会弹保存对话框**）。打开图片检查：启用了 `blocks` 的页面每块有蓝色外框与紫色标题，块框包住该块全部符号、电源符号文字和位号，边界不切字/不被右下图框压住；最小测试电路若未分块应为自然排布、无多余外框/临时器件；位号可读不重叠、网络标签拼写一致且不过量、引脚/导线/电源符号连接正确、未用引脚有红色 X、图框标题栏完整。多页原理图接口可能返回 zip，此时逐页激活检查或拆包看图。
   - **已知导出差异（4.1.128 实测）**：同一 headless 会话内 build/修改后立即导出，`schematic.png` 是完整 A4（含图框）；关闭并重新打开工程后再导出，`sch_ManufactureData.getPngFile` 可能返回不含图框的裁切图（`.esch2` 中 `Drawing-Symbol_A4` 组件仍在，标题栏也在）。看到裁切图不要直接判“没放图纸”：先核对模板组件/在 GUI 中打开确认；需要完整 A4 渲染图时，尽量在写入后的同一会话内导出，或重新写入图纸/标题栏后再导出。
6. 把实际结果记入校验证据（见 `checklists.md`）：`erc.errors` / `erc.warnings`。

## 6. 完成判据

- [ ] 电源树每路都有来源、电压、电流估算与去耦
- [ ] 适用时：USB-C 双 CC 5.1kΩ 下拉、锂电充电管理电路齐全
- [ ] I2C 上拉存在且地址无冲突（`board.i2c_pullups_present` / `board.i2c_address_conflict`）
- [ ] 启用分块的页面每个功能块有外框与不遮挡的标题，框线完整包住块内器件与电源符号文字；未分块的最小测试电路保持自然排布；单页不过密（> 50 个带位号器件或 > 3 块时已拆页/说明）；没有遗留临时探测器件
- [ ] 无未解释悬空引脚；未用引脚已显式标 NC（IR `no_connects`）；位号唯一；网络命名一致、标签不过量
- [ ] ERC 0 errors 并已由 `wishboard lceda evidence` 自动记录（或 `qa.record` 写入实测值）
- [ ] 已导出 `schematic.png` 并完成目视自检，文字结论已记录
- [ ] 已打检查点 `schematic_built`、必要时 `erc_clean`