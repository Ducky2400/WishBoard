# PCB 施工手册（pcb playbook）

进入 **布局 / 布线 / DRC / 导出阶段** 前读取本册；命令与接口签名以当前版本 `lceda-pro doc api` / `doc format` 为准。

## 0. 参考工程校准（立创·Candis-ESP32S31，v0.5-Beta1）

> 来源：用户提供的立创开源广场官方开发板，实测解析与导出记录见 `docs/reference-candis-s31.md`。它是 **6 层高密度板**（38.0 × 38.7 mm、291 器件、顶层 200 / 底层 91、302 网络、3850 段铜线、613 过孔），下列数字用于校准“人画板做到什么程度”，**不要照抄线宽/孔径/层数到普通双面板**。

- **层叠按回流与密度定**：`1 Top` / `15 GND` / `16 sig` / `17 power` / `18 AGND` / `2 Bottom`；顶层/底层/内层整板 GND+AGND 铺铜，层 17 再做局部电源岛（`TG28_VSYS`、`AUDIO_PA_PVDD_SW`、`CAM_DVDD_1V5_SW`、`VCC_3V3_MAIN`）。普通双面板至少保证双面 GND 覆铜 + 缝合过孔；四层板优先“信号/GND/电源/信号”。
- **规则按网络类分级**：官方规则最小线宽 3.5mil / 默认 4mil、基础间距 4mil（另有 6mil）、电源类默认 12mil、过孔 14/8mil、差分 4.6mil；实测线宽大量 4mil（1735 条，细间距扇出）+ 12mil（577 条）+ 15/20mil 主干。**教训**：单一全局线宽不够，至少分“普通信号 / 细间距局部扇出 / 电源主干 / 差分”四类；电源主干和地过孔要明显加粗/成组。
- **过孔用途**：613 个过孔中最常见是 GND（249 个，约 41%），说明地 stitching 是主要用途，不是只有换层才打孔。
- **覆铜 + 禁布**：14 个 `POUR`，同时有 136 个 `PROHIBIT` 禁布区（连接器、天线、安装孔、板边等）；铺铜不是“整板铺满就完事”，禁布区与局部电源岛要一起设计。
- **去耦量化基线**：61 个可匹配同网络电容的 IC 电源焊盘，最近电容距离中位数 1.68 mm（P25 1.35 / P75 3.61 / P90 5.10），35/61 ≤ 2 mm、43/61 ≤ 3 mm。**目标：主要 IC 电源脚去耦 ≤ 2 mm；> 3 mm 必须说明原因或调整布局**（输入连接器/负载开关的大电容不属于 IC 去耦，可单独归类）。
- **关键网络先约束**：官方 302 个网络里有 3 组差分对（`DP1/DP2/DP3`）和 2 个等长组（`FLASH`、`FLASH_0`）；高密度板常见，普通板如果有时钟/高速/USB 也应在自动布线前建好网络类与规则。
- **丝印给人看**：17 条丝印含 `PWRON`、`RESET`、`BOOT`、`+`、`-`、`OTG`、`3V3`、`SDA`、`SCL`、`GND`、`MIC-1` 等；接口、按键、极性、引脚名要上丝印，不是只放原理图。
- **局限**：该板底层器件占 31%、线宽低至 4mil，依赖 6 层与精细工艺；低成本双面板不能直接套用。它证明的是“分页/分区、按网络类约束、就近去耦、地缝合、禁布与丝印”这些工法，而不是某一组激进数值。

## 1. 进入 PCB 之前

- 原理图 ERC 已通过、网络表定稿；器件封装与焊盘已按手册或系统库核对。
- 用 `doc format` 查 PCB 文档格式；迁移/导入变更后等画布一致屏障，再核对**器件数、网络数与原理图一致**（不一致先别往下走）。
- **从原理图导入（4.1.128 实测）**：先打开并 `DMT_EditorControl.activateDocument(tab)` 目标 PCB → `PCB_Document.importChanges(undefined, true)`（`force=true` 跳过确认）→ 等约 0.9s 后回读 `PCB_PrimitiveComponent.getAllPrimitiveId()/get(ids)`，按位号核对器件是否齐全，并读 `getAllPinsByPrimitiveId` 核对焊盘网络与期望网络表逐引脚一致。空骨架导入前若已有器件必须中止，不要叠画。
- 把 BoardSpec 里的结构约束抄到手边：尺寸上限、安装方式、外壳条件、供电与负载电流、主控是否带天线。

## 2. 结构先行（顺序不能反）

1. **板框（先有审美与工程理由，再谈灵活）**：按尺寸上限内缩一点留余量；**板框必须完整包住连接器本体/外廓（含旋转后的封装轮廓），不能“出板”**——先按封装几何算旋转后的世界坐标包围盒，再定板边并留 10–15mil 余量。IR `board.outline_mil` 支持矩形 `{x,y,width,height,radius?,line_width?}`（`radius` 为圆角半径）或任意简单多边形 `{points:[[x,y],...],line_width?}`（世界坐标 Y 向上，可重复首点闭合；校验拒绝 <3 顶点、零面积、自相交并检查器件 anchor 点在板内）；`board.copper_pours`（整板覆铜）和 `board.mounting_holes`（安装孔）也已进 IR 校验。
   - **默认选型**：**贴合内容、长宽比例均衡的圆角矩形**（圆角常用 1–2mm，取 `radius` 时核对圆角弧线不切角部器件/铜/丝印；示范板因 USB-C 靠左上角，取 `radius=50mil` 使 `x+r=80 < J1` 左缘 86.1mil）。四边余量按结构分配（贴边连接器侧按封装留 10–15mil，其余 SMD 离边 ≥1mm），不必死守旧尺寸，也不要为凑统一边距把板放大。
   - **留白也是构图**：板面空区不要急着切掉；把板名/接口标识/极性/版本块居中放进自然留白区，让接口、连接器、按键形成对角或轴线平衡（示范板左上 USB-C / 右上排针 / 左下标题 / 右下按键），整体看起来像可制造的产品，而不是“把器件围起来的线”。
   - **真正需要时才用异形**：外壳限位缺口、避让大件/结构柱、安装耳、接口伸出、拼板工艺边等有明确结构收益时才用多边形；禁止为消一小块空白切出单个按键小凸台/锯齿缺口——比例失衡、无可制造收益、还增加边角余量与丝印越界风险。判据：每条非矩形边都应能说出结构或装配理由；说不出来就回到圆角矩形。
   - 异形板框要逐段检查器件、铜皮、丝印到各段板边/内角的余量（SMT 器件目标 ≥1mm，连接器贴边按结构另算）；圆角矩形也要检查四角弧线是否切到封装外廓（`validate_ir` 只查 anchor，不查旋转后 bbox）。
   - 4.1.128 实测写法：必须在 `BOARD_OUTLINE` 层（layer 11）创建闭合 `PCB_PrimitivePolyline`（`PCB_PrimitiveLine.create` 不支持板框）：
     - 矩形/圆角矩形：`eda.pcb_MathPolygon.createPolygon(['R', x, y, w, h, 0, radius])`（`EDA.pcb_PrimitivePolyline.create('', 11, poly, lineWidth, false)`）；单位 mil，`(x, y)` 为板框左上角，板框向下延伸到 `y - h`。
     - 任意多边形：点路径 `[x0, y0, 'L', x1, y1, ..., x0, y0]` 传给 `createPolygon`；顶点直接写世界坐标（Y 向上，与器件坐标同系，无需翻转），自动布线/DRC/导出均能识别。没有闭合板框时 `startAutoRouting` 会直接 `AUTO_ROUTE_FAILED`。
2. **安装孔**：`2x_m2.5`→2 个、`4x_m2.5`→4 个、`4x_m3`→4 个、`no_holes`→不布置；IR 现可直接写 `board.mounting_holes: [{x, y, diameter, plated?}]`，驱动用 `pcb_PrimitivePad.create(12, ' ', x, y, 0, ['ELLIPSE', diameter, diameter], '', ['ROUND', diameter], 0, 0, 0, !!plated, 0)` 落盘。**4.1.128 坑**：`padNumber=''` 会让 EDA JS 抛 `Cannot read properties of null (reading 'map')`，`padNumber='MH1'` 会在孔内渲染字样，统一用单空格 `' '`；示范板 2×M2 非金属化安装孔取直径 87mil≈2.2mm（M2 间隙孔），位于底部 `(110,-890)`/`(1360,-890)`。
   - M2.5 螺钉通孔常用钻孔 2.7–2.8mm，M3 约 3.2mm，M2 间隙孔约 2.2mm（以实际螺钉/铜柱规格为准）。
   - 孔中心距板边至少 `孔径/2 + 1mm`，避免破边；孔周围按螺帽/铜柱直径留禁布区，不放器件。
3. **连接器贴边且开口朝外，本体不出板**：USB-C 等对外接口本体贴板边、开口朝外（朝板边/板外），方便插拔并与外壳开孔对齐；同侧连接器排开不打架。**朝向要按封装几何核实**：4.1.128 实测 `TYPE-C-31-M-12`（`J1`）默认 `rotation=0` 时本体从焊盘行向板内延伸、开口朝板内；设 `placement.rotation=180` 后开口朝板上边/板外，焊盘行翻到板内 `y≈-262.4mil`，但本体前端（封装轮廓 y=+88.823mil 旋转后）落到 world `y≈+35.55mil`：若板框上边仍在 `y=0` 就会看到黄色外廓“出板”约 35.55mil。示范板把板框上边扩到 `y=+50mil` 后，本体 world y≈`-253.8..+35.55mil` 完整落在板框内、前端距板边约 14.45mil（最终收紧圆角矩形时上边仍保持 `y=+50mil`）。**规则**：旋转/导入后必须读回焊盘与封装外廓的世界坐标，并放大看导出 `pcb.png`，确认连接器本体完全在板框内、开口朝板外，别只看封装原点或 DRV 文件。
4. **天线净空**：带无线模组时，天线区优先探出板边；否则全层净空（不铺铜、不走线、不放器件），范围按模组硬件设计指南。净空区内禁止覆铜。
5. **大件优先**：屏、蜂鸣器、电池座、大电容、按键先摆定位置，小器件后补。

## 3. 布局分区与就近原则

- 摆放顺序：结构件/连接器 → 电源入口与保护 → 电源转换 → 主控 → 传感器/外设 → 去耦、上拉、限流等小器件。
- **电源路径短粗**：输入 → 保护 → 稳压/充电 → 负载，流向清晰，不绕圈，不让大电流穿过敏感区。
- **去耦就近与布局通道**：每个电源脚旁放 100nF，必要时再并 10µF；先大后小，尽量同层、靠近引脚（`examples/usb_c_3v3_breakout` 实测按 `10uF→100nF→LDO→100nF→10uF` 直线排开，且 100nF 更靠近引脚）。**量化目标：主要 IC 电源脚到同网络去耦电容 ≤ 2 mm，> 3 mm 必须解释**（参考官方开发板实测中位数 1.68 mm；连接器输入/负载开关电容不按 IC 去耦算）。**外廓防重叠**：IR 写入后必须回读封装世界 bbox（含旋转），做两两重叠=0 与邻件最小间隙检查（SMT 回流基线 ≥0.5mm/20mil；需烙铁/热风返修的器件周边目标 ≥1mm/40mil，0603/0805 常用 0.5–1mm 通道）；不要只信 `validate_ir` 的 anchor 在板框内检查——示范板曾因此把 `C2` 放进 `U1` 外廓、`R4` 贴 `SW1` 2.4mil。
- **按键/接口周边留操作与布线空间**：轻触按键、排针周边的小器件（上拉电阻等）不要塞进大件与电容的夹缝；可移到按键上方/外侧并水平摆放，既保留按键机械空间又让自动布线有通道。

### 3.1 焊接与 SMT / DFA 基线（原型到小批量）

- **间距按工艺分档**：SMT 回流按封装 courtyard 算，相邻器件外廓间隙基线 ≥0.5mm（20mil）；连接器、SOT-23、按键周围等需要烙铁/热风返修的位置尽量 ≥1mm（40mil），至少留出镊子/烙铁头进入通道。原型优先 0603/0805、SOT-23、2.54mm 排针等易焊封装，不盲目上 0201/0402；高密度必须用小封装时先确认贴片厂能力与钢网。
- **细间距连接器**：USB-C 等细间距焊盘要求绿油桥（solder mask web）、钢网开孔按 pitch 内缩（0.5mm pitch 常用 0.10–0.12mm 钢网），不在焊盘上直接打无填充过孔（盘中孔需板厂塞孔/电镀填平工艺）。连接器焊盘行前方/两侧留 1–2mm 返修空间，不把小阻容塞进焊盘正下方或连接器/按键与其它大件的夹缝。
- **SMD + THT 混装顺序**：一般先 SMT 回流（细间距连接器、阻容、IC）再焊通孔（排针、轻触开关、连接器外壳脚）或选择性波峰焊；THT 焊盘周围留烙铁/锡流空间，THT 地焊盘接大铜面时用 `Divergent` 热焊盘（thermal relief）避免手工焊不上锡。实测设置方式：`const a = p.toAsync(); a.setState_HeatWelding({connectionMethod:'Divergent', divergenceSpacing:10, divergenceLineWidth:8, divergenceAngle:45}); await a.done();` 再 `getState_HeatWelding()` 回读；`pcb_PrimitivePad.modify(id,{heatWelding:{...}})` 会被接受但**不持久化**，不要用。示范板 8 个 GND 通孔焊盘实测回读 `Divergent` 且 DRC 通过。
- **同型同向与极性**：同封装尽量同方向摆放，便于贴片/AOI/维修；LED 阳极/阴极、IC pin1、排针 pin1 丝印清晰，位号不压焊盘、不被走线压住；旋转 180° 器件的位号要复核是否倒置。
- **板边与装配**：除贴边连接器外，SMD 器件离板边/拼板 V-cut ≥1–2mm；异形板框要按各段板边分别核对，圆角矩形则同时核对直边与四角弧线（示范板 `R4` 距下边约 74mil、`SW1` 距下边 71.9mil、`J2` 右缘距板边 45mil、`radius=50mil` 弧线不切 J1 角部外廓）；高件（按键/排针/连接器）不要挡住小件贴装、镜头或 AOI 视线。批量 SMT 时在板上或工艺边加 2–3 个 1mm 圆形 fiducials（阻焊开窗），并按需要拼板；**低密度 0805/SOT-23 + 模块原型不必机械加 fiducials**（会白占版面无定位收益，示范板本轮评估后未加）；v0 原型脚本暂未自动生成 fiducials/拼板，必要时写进生产说明或后续 IR 能力（`MARK_POINT` 尚未实测）。
- **回流小器件铜平衡**：0603/0805 两端焊盘铜/热连接尽量对称，一端接大铜面时用热焊盘或对称走线，减少立碑、偏位；自动布线后放大看小器件两端与焊盘连接是否均匀。
- **审查清单**：布局后核对 courtyard 最小间隙、连接器/按键返修区、THT 热焊盘、极性/位号丝印、是否有小器件被底层走线/丝印压住，并把结论写进布局说明；这些属于 DFA 人工/脚本核对项，不都由 DRC 自动报出。
- **晶振/时钟**（如有）：紧贴芯片，下方不穿信号线，外围包地。
- **热与传感器**：LDO、充电 IC、主控发热区远离 SHT3x 等温湿度传感器；传感器靠板边通风处，远离热源。
- **可操作性**：按键、LED、调试排针、测试点放在手能摸到、眼能看到、探针能碰到的位置。
- 所有网络保证连通性，不靠"看起来连了"；未连通飞线在 DRC 前清零。
- **程序化摆放（v0 实测）**：导入后用 `PCB_PrimitiveComponent.modify(primitiveId, {x, y, rotation})` 写入 IR 中的布局坐标（单位 mil；旋转为逆时针角度，焊盘会随旋转改变坐标与网络归属，必须写后回读 `getAllPinsByPrimitiveId` 复核）。当前最小闭环采用 IR 中的确定性坐标；`PCB_Document.autoLayout` 已存在于 4.1.128 文档但尚未纳入驱动实测，使用前先验证结果与坐标单位。最小 `minimal_blinky` 实测板框 800×400mil、器件沿中线布置，导入后修改坐标即可被自动布线器识别。

## 4. 布线

### 线宽分级（1oz 铜、温升约 10°C 的保守经验值，长线/高温环境再加宽）

| 用途 | 建议线宽 |
|---|---|
| 普通信号 | 0.2mm（长线/时钟可 0.25mm） |
| 去耦、上拉等短支路 | 0.3mm |
| 3.3V 电源主干 | 0.4mm 起 |
| 5V 电源主干 | 0.6–0.8mm |
| 负载 ≥1A 的主干 | 按每安培 ≥1mm 起，尽量短、多过孔换层，必要时开窗加锡 |
| 板厂常规工艺 | 线宽/间距 0.2mm 稳妥；极限约 5mil(0.127mm)，以板厂工艺能力为准 |

- 以上为双面板/常规工艺基线；高密度板（BGA/QFN/细间距）允许局部 4–6mil 扇出，但只限短扇出段，并在规则里单独设类。参考官方 6 层板：全局默认 4mil、间距 4–6mil、电源类 12mil、差分 4.6mil、过孔 14/8mil——说明规则应按网络类分级，不能只设一个全局宽度。

### 顺序与策略

1. **先关键后一般**：电源主干、USB 差分（如有）、晶振、传感器走线先手工布或约束好，再跑自动布线。连接器附近的阻容/下拉要按真实引脚左右对位（如 USB-C CC1/CC2 分别贴近其 pin 而不是按位号顺序摆），先消除结构性交叉再交给自动布线；否则自动布线只能靠换层绕行补救，既难看又会挤压电源通道。
2. **自动布线按 `autoroute-spec.md` 执行**：官方极速引擎只当候选生成器；统一用 `wishboard lceda autoroute`（MCP：`lceda.autoroute`）调用，默认会先建 `pre_autoroute` 检查点，再启动 `ULTRA_FAST` 作业、轮询状态/停滞检测/超时取消、等 1.2s 后量测飞线/DRC/网络长度/过孔/线宽并分级 `pass / partial / failed`。不要再手写 `{optimization:2}` 之类零散参数直接调用；确需查签名用 `doc api`（`IPCB_AutoRoutingProps` / `EPCB_AutoRoutingOptimization` / `IPCB_AutoRouteEngineConfig`）。
3. 关键参数（4.1.128 实测）：`existingPrimitiveMode`：`KEEP` 保留已有铜 / `REMOVE` 推倒重布；`engineConfig.layers` 只放启用信号层（`type==="SIGNAL" && layerStatus===1`）并按层分配 `V/H`；`engineConfig.classes` 给电源网络类设 `width/priority`，普通信号兜底 `width:10, priority:1`（单位 mil；默认 5V=24、3V3/GND=16、信号=10，可由 `--widths` 覆盖）；极速引擎忽略 `RoutingNets/cornerStyle/layers/ignoreNets` 等顶层字段；取消或超时会丢弃几何，不会留下半成品铜。
4. **自动布线后必须审查**：`partial`/`failed` 不得声称已布通；先看 `artifacts/autoroute.json`（飞线是否清零、DRC `checkDetailed` 是否 `passed` 且无 `incomplete`、电源线宽是否达标），再把 `pcb_autoroute.png` / `pcb.png` 交给目视检查：电源线径、绕远、瓶颈、孤岛或细长「天线」走线、天线净空。不达标按 `autoroute-spec.md` 的重试/回退策略处理（最多 2 次自动重试，之后手工修或回滚检查点）。
   - **实测限界（`examples/usb_c_3v3_breakout` v4，`J1 rotation=180`，底层 GND 覆铜）**：官方极速引擎只当信号候选，不保证 USB-C 多焊盘同网络全部连通——后处理前首轮 `partial`（1628ms、飞线 24→1 仅 `VBUS_5V`、导线 102、过孔 3、总长 5161.66mil、DRC 2 项含槽孔间距与未连接；`USB_CC1`/`USB_CC2` 已顶层直连）。且把 VBUS 绕到底层会切出长 U 形地槽并挤占 `R1/R2` 地过孔通道；本板最终**底层整面 GND、VBUS 全顶层 24mil**：`B4A9` 从 `(185.5,-262.4)` 下到 `y=-458`→45°到 `(205,-477.5)`→沿 R2/R1 下方到 `(378.13,-477.5)`→45°汇到 `(435,-420.63)`；`A4B9` 从 `(374.49,-262.4)` 下到 `y=-360.12`→45°汇到同点→水平入 `C1 pad1`，再 `C1→C2→U1 pin3`；R1/R2 底部 GND 焊盘 `(236,-419.66)`/`(320,-419.66)` 用 16mil 短线共享中间过孔 `(278,-419.66)`（12/24mil）入底层地，其余 SMD GND 走 16mil 短桩 + 12/24mil 过孔下底层地，USB-C 后侧两个外壳槽孔底层补线。**`postroute_polish.py` 清掉自动 GND/VBUS 铜并重建后禁止再跑 `autoroute --mode keep`**（旧版实测二次 keep 多写 56 根 GND/VBUS 线，导线 68→138、总长 3770→6380mil）；改用只读 `lceda measure` 得 **`pass` 快照**（飞线 0、导线 68、过孔 10、总长 3770.54mil、DRC 0）。
   - **DRC 抓不到机械/观感问题**：`SW1` 轻触开关本体中心没有铜/禁布对象，走线穿过开关体时 DRC 仍可能 0 错；只有放大看图才发现。收工前必须放大检查连接器槽孔、开关/按键/大件本体内部是否被走线穿过，以及所有连接器同网络引脚是否真连上（看飞线/DRC + 图），发现则人工绕行并重跑 `evidence` + `export`。v4 布局已把按键/开关区域改为底层地平面承接，避免在开关中心走长线。
5. 过孔：尽量少；电源换层至少 2 个过孔；不在焊盘上直接打孔（盘中孔除非板厂工艺明确支持）。GND 过孔是 stitching 主力（参考官方 613 过孔中 GND 占 249 个，约 41%），覆铜后在地铜关键位置成组打孔，别只把过孔当换层工具。
6. **覆铜（IR 已支持，4.1.128 实测）**：GND 整板覆铜并与 GND 焊盘可靠连接；低密度双面板优先**底层整面 GND + 顶层走线/丝印可读**，高密度/高速再上四层板（信号/GND/电源/信号）或双面铺铜 + 缝合过孔。IR 写 `board.copper_pours: [{net:'GND', layer:2, inset:10, fill:'solid', name:'GND_BOTTOM', priority:0}]`；驱动调 `pcb_PrimitivePour.create(net, layer, complexPolygon, fillMethod, preserveSilos, name, priority, lineWidth, lock)` 后必须 `pcb_PrimitivePour.rebuildAllCopperRegions()` 并回读 `pours/poured_count`，再检查 DRC。**不要盲目双面实心 GND**：示范板实测顶层+底层都铺实心 GND 会让整板预览发红、顶层走线几乎不可读；若必须双面铺铜，先确认预览可读/网络高亮并留 stitching。铺铜要避开天线净空、安装孔、板边禁布区；局部电源岛单独网络，不与 GND 混铺。

## 5. DRC 与修复顺序

1. 激活 PCB 文档并等待就绪（`openDocument(pcbUuid)` → `waitForDocumentReady`），等约 1.5s 让画布稳定后跑 **`PCB_Drc.checkDetailed({includeGroups:true})`**，返回 `{state, totalCount, failedItems, violations, groups}`：
   - `state` 可为 `notChecked / checking / passed / failed / incomplete`；
   - `failedItems > 0` 表示结果不完整；`checkDetailed` 若抛 `INCOMPLETE_RESULT` 必须视为未通过（驱动会降级尝试 `PCB_Drc.getDrcResult()` 取证并标 `incomplete=true`，仍拿不到则记 `errors≥1`），不要用旧式 `PCB_Drc.check(true,false,false)` 布尔结果臆断通过。
   - 省事做法：`wishboard lceda evidence`（MCP `lceda.evidence`）自动逐页跑 ERC + PCB DRC，并读 Protel2 网表做原理图↔PCB 对比（网络块 `( 网络名 / 位号-引脚 ... )`，只取首 token，忽略 pin type 差异），写入 `verification.json`。
2. 按影响从大到小修，一类一类来：
   1. 未连通 / 飞线残留（`PCB_Document.getRatlines({limit,cursor})` 分页读完，`hasMore/nextCursor`）；
   2. 短路、间距不足；
   3. 线宽、焊盘、孔径；
   4. 丝印压焊盘、字符方向不一致、极性缺失；
   5. 板框与安装孔。
3. 每修一轮等屏障再复跑，直到 **DRC 0 errors**（`state=="passed"` 且 `totalCount==0`、`failedItems==0`）；warnings 逐条解释或修掉。
4. 记录证据到 `verification.json`（推荐直接由 `lceda evidence` 自动写入）：
   - `erc.errors` / `erc.warnings`
   - `drc.errors` / `drc.warnings` / `drc.passed` / `drc.incomplete` / `drc.source`
   - `netlist.sch_nets` / `netlist.pcb_nets` / `netlist.mismatches`
   - `board.*`：`connectors_on_edge`、`mounting_holes`、`antenna_keepout`、`decoupling_near_pins`、`trace_widths_ok`、`outline_mm`（人工/读回核对）
   - `autoroute.*`：自动布线摘要（`wishboard lceda autoroute` 自动写入）；人工后处理后的最终指标用只读 `wishboard lceda measure`（`artifacts/route_measure.json`），不要再跑 autoroute

## 6. 丝印与收尾

- 位号不压焊盘、不糊成一片；极性标识（二极管、LED、电解电容、排针 1 脚）必须有。
- **旋转 180° 器件位号方向**：4.1.128 实测 `rotation=180` 的器件（如 `D1`、转正后的 `J1`）其 `Designator` 属性即使 `rotation` 改 0/180、回读正常，渲染仍倒置；当前示范做法是隐藏该属性，并用 `pcb_PrimitiveString.create(layer=3, ...)` 在合适位置画正立的 `D1` / `J1`（见 `examples/usb_c_3v3_breakout/postroute_polish.py`）。其他位号用 `pcb_PrimitiveAttribute.modify(id,{x,y,rotation:0})` 挪到轮廓外空白处，再用 `pcb_PrimitiveString.create` 加人机标识。
- **位号坐标是文字边界而不是中心**：4.1.128 `Designator` 属性 `origin=LEFT_BOTTOM`，改 `{x,y}` 时 `x` 是文字左边界、`y` 是底部；放位号时必须按文字宽度预留右侧余量并放大看 `pcb.png`，确认不越板边（含圆角/异形边）、不被铜线/过孔压住（示范板 v4：`U1` 位号左移避开 GND 过孔，`R3` 放 `(1080,-400)`、`+` 放 `(1170,-392)`、`LED` 放 `(1250,-392)`，三者留距不连读；`R4` 位号在右侧 `(1150,-620)`）。
- 丝印文字不要被长走线穿过（黄色字压在蓝/红线上会难读）：调整文字位置，或把该支路改到底层绕行；改完必须重新导出 `pcb.png` 放大复核。
- **人机接口标识上丝印**：按键/复位/BOOT 等写明 `RESET`、`BOOT`、`PWRON`；接口标 `+`、`-`、`3V3`、`GND`、`SDA`、`SCL` 等；参考官方开发板 17 条 `STRING` 全用于这些标识与引脚名，不是只放参考位号。
- 板面丝印写清：板名、版本号、日期；测试点/接口功能标注。
- 板名和版本号与工程名、README、下单文件名一致，避免拿错版本打样。

## 7. 导出与下单前

1. 打检查点 `routed`、`drc_clean`、`exported`。
2. **一键导出**：`wishboard lceda export`（MCP `lceda.export`）输出到 `artifacts/`：
   - `gerber.zip`（`getGerberFile` 返回无扩展名的 zip File，保存时命名 `.zip`）、`bom.csv`、`pick_and_place.csv`、`pcb_netlist.net`（Protel2）、`pcb_doc.pdf`、`pcb.png`、`schematic.png`（多页可能为 `schematic.zip`）、可选 `pcb_3d.step`（`--3d`，较慢），以及解析后的 `bom_summary.json`；
   - PNG/PDF/STEP 同步/保留在 `screenshots/` 或 `artifacts/` 供驾驶舱与目视自检。
   - 底层存盘一律用 `sys_FileSystem.saveFileToFileSystem(绝对路径, File|Blob)`（父目录必须先创建；CLI 打开的会话不受路径白名单限制）。**不要用 `saveFile`（会弹保存对话框）**。
   - BOM 与坐标文件是 **UTF-16LE（带 FF FE BOM）的制表符分隔文本**，不是逗号 CSV；`bom_summary.json` 已按表头解析好（位号/数量/立创料号等），成本与可采购性仍要人工/联网核对。
   - 不用默认导出 `getInteractiveBomFile`（实测 43MB 级别，非必要不导）。
3. **目视自检（必须）**：实际打开 `artifacts/pcb.png` 与 `artifacts/schematic.png` 检查——走线与过孔、电源线宽、丝印位号与极性、连接器贴边、天线净空、板框外形、测试点与接口标注；把结论写进时间线/记录。
4. BOM 核对：料号可查、无缺货、关键料有替代、成本不超预算 → 记录 `bom` 证据（`bom.all_lcsc` / `unavailable` / `alternatives` / `cost_cny` / `budget_cny`）。
5. 生成 QA 报告（`wishboard qa report` 或 MCP `qa.verify`），确认 **order_ready = 是**。
6. **付款下单由人完成**；下单后实板点亮再补 `bringup` 证据（D5）。

## 8. 完成判据

- [ ] 板框不超尺寸上限，安装孔数量/孔径/位置正确（`board.outline_mm` / `board.mounting_holes`）
- [ ] 连接器靠边且开口朝外（旋转/导入后已回读焊盘坐标并看 `pcb.png` 核实；USB-C 开口朝板外/板边，不朝板内）
- [ ] 无线模组天线净空达标（`board.antenna_keepout`）
- [ ] 去耦就近、线宽分级达标（`board.decoupling_near_pins` / `board.trace_widths_ok`）；主要 IC 电源脚去耦目标 ≤ 2 mm，> 3 mm 已解释
- [ ] 层叠与网络类已明确（双面板至少保证完整 GND 平面：低密度简单板可用底层整面铺铜 + 顶层走线，双面铺铜须核对可读性与缝合过孔；细间距/电源/差分按类设规则）；覆铜后重建 `rebuildAllCopperRegions()` 且 DRC 通过，铺铜避开机壳/天线/安装孔禁布区，THT 地焊盘设置热焊盘
- [ ] 丝印有人机接口与极性标识（`RESET`/`BOOT`/`+`/`-`/引脚名等），位号不压焊盘
- [ ] ERC 0 错、DRC 0 错、网表一致，证据已由 `lceda evidence` 自动采集（D3 pass）
- [ ] 自动布线结果 `pass`（`artifacts/autoroute.json`）或已手工修完并重新取证；`pcb.png` / `schematic.png` 已目视自检
- [ ] Gerber/BOM/坐标/PDF/渲染图齐全（`lceda export`），BOM 核对证据已记录（D4 pass）
