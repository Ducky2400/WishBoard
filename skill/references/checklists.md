# 阶段检查清单与校验证据（checklists）

本册在 **各阶段收尾、导出前、下单前** 读取。清单编号对应 `kb/rules.json`；能自动判定的规则由 `wishboard qa report` / MCP `qa.verify` 检查，证据写在本次运行目录的 `verification.json`。示范板的实测数值只在 `examples/usb_c_3v3_breakout/README.md` 供对照，不作为清单门槛。

## 1. 阶段清单

### 规格确认（进入生成前）
- [ ] BoardSpec 的 A 类必答字段全部确定（用户回答或明确接受推荐默认值，`source=user|default` 可追溯）
- [ ] 无阻塞冲突（C1、C2 清零）；`wishboard spec check spec.json` 通过
- [ ] 已定级 A / B / C（`drive.set_grade` / `wishboard grade`），定为 A 才对外说「可下单」

### 原理图（→ 检查点 `schematic_built`）
- [ ] 网络命名表、位号段已统一；位号无重复；跨页用网络标签/端口；短导线直接接电源符号/引脚时不重复标网名
- [ ] 图框与标题栏完整且所选标准图幅与内容可读性匹配（优先 A4，复杂单页可按需 A3）；图纸模板已改专用位号 `SHEET` 并隐藏，不与真实器件 `U1` 等重名（驱动已内置）
- [ ] 分块与分页按功能边界和可读性组织，不设块数上限：最小测试电路（如 `minimal_blinky`）保持自然排布、`blocks=[]`；有多个功能域或用户希望按功能阅读时按需分块（蓝色外框 + 紫色标题），不要把强耦合功能域硬拆碎或为凑块数合并不相关电路；**块框按渲染可见外廓自适应贴合、贴边**（外廓含器件本体、属性文字、引脚/导线端点、网络标签完整文字；统一小内边距、四边留白均匀、标题行留白），完整包住块内全部符号、电源符号文字、位号/值，不切字、不越出图框、避开标题栏；**逐块检查穿插**：块框之间不重叠，框线不穿过任何器件/引脚/导线/网络标签/注释/标题栏；**相邻框统一小间距并整体对齐**（常用 6–15 图页单位，不留 >30–50 单位大空洞；短桩长网络标签按文字宽度竖排/移位，不能伸出框线或压器件）；单页清楚可读就留单页，功能域多/标注拥挤/跨区连线难读时按功能拆多页（跨页用同名网络标签/端口，每页保留标准图幅图框/标题栏/页码；图幅优先 A4，复杂页可按需 A3）；不用固定器件数或块数阈值机械拆分；无临时探测器件/多余测试排针
- [ ] 电源树每路有来源、电压、电流估算、去耦电容
- [ ] 适用时：USB-C 双 CC 5.1kΩ 下拉；锂电充电管理电路；I2C 上拉（整条总线一组）且地址无冲突
- [ ] 未用引脚已处理（NC / 接固定电平），无未解释悬空输入；IR `schematic.no_connects` 已逐脚列明且与网络不冲突；驱动写后确认库器件全部真实引脚均有去向
- [ ] 关键计算写进注释（LDO 功耗、LED 限流、充电电流设定电阻）

### ERC（→ 检查点 `erc_clean`）
- [ ] 激活每个原理图页并等待画布一致后采集；`fatalError/error` 计错，`warn` 单列（`wishboard lceda evidence` 已封装，直接写 API 见 `lceda-api-notes.md`）
- [ ] `wishboard lceda evidence`（或 `lceda.evidence`）自动写入 `erc.errors` / `erc.warnings` / 逐页统计
- [ ] ERC 0 errors；warnings 逐条说明或修掉
- [ ] 导出 `schematic.png` 并目视自检（分块页逐块确认外框自适应贴合、贴边、四边留白均匀、相邻框统一小间距且整体对齐、紫色标题在框内、边界不切字、无块间重叠/框线穿插器件或标题栏；条件允许时做像素级内容外廓/留白量测，确认框线上无内容；未分块的最小电路为自然排布不加框；多页 `schematic.zip` 拆包逐页检查图框/标题栏/页码与跨页网络命名一致；位号、网络标签不过量、连接、未用脚红 X）

### 布局（→ 检查点 `pcb_placed`）
- [ ] 器件数、网络数与原理图一致（迁移后先核对再继续）
- [ ] 布局后跑 `wishboard lceda layout-check --run <id>`：外廓重叠 = 0（L1）、邻件间隙满足 SMT 回流基线 ≥ 20mil / 连接器/SOT-23/按键等返修区目标 ≥ 40mil（L2，返修目标低于 40mil 报 warn）、板框包住旋转外廓（L3）、连接器贴边且 USB-C 开口朝外（L4）、丝印不越板框/不压焊盘/文字不重叠（L5）；布完线/清理后再跑一次核对 L6 走线角度（≥2mil 段按 45° 整数倍判，<2mil 微段单列）、L7 转角（直角/回勾 fail、软折 warn）、L8 工艺下限（过孔 0.45/0.2mm、过孔不大于焊盘、线宽 ≥3.5mil、丝印字高 ≥32mil）、L9 穿器件、L10 T 型分叉与 L11 同网并行冗余（warn，逐条确认）；报告落盘 `artifacts/layout_check.json`，并继续放大看图确认（示范板实测数据见 example README）
- [ ] 焊接/SMT/DFA 核对：细间距连接器绿油桥与无未填充盘中孔；SMD+THT 混装顺序与 THT 地焊盘热焊盘（`Divergent` 并回读确认）；同封装方向/极性/位号可读（不被走线、过孔或底层铜压住）；除贴边连接器外器件离板边 ≥ 1–2mm；低密度原型可不加 fiducials/拼板但写明评估结论
- [ ] 板框不超尺寸上限；**外形先有审美与工程理由**：默认贴合内容、比例均衡的圆角矩形（`radius` 核对四角弧线不切器件/铜/丝印）；只有外壳限位/避让大件/安装耳等真实结构需求时才用任意简单多边形（`points` 世界坐标 Y 向上，≥3 顶点、面积>0、不自相交，`validate_ir` 校验）；不为消空白切单个小凸台/锯齿缺口。逐段检查器件、铜皮、丝印距板边余量；安装孔数量/孔径/位置正确，孔周围禁布、孔内不显示多余焊盘号
- [ ] 连接器靠边、**开口朝板外/板边**（不是朝板内），且**连接器本体/外廓完整落在板框内、不出板**；旋转/导入后回读焊盘、槽孔与本体世界坐标并放大看 `pcb.png` 确认（示范板的 USB-C `rotation=180` 与板上边余量见 example README，按当前器件几何核算）；大件先摆定
- [ ] 无线模组天线净空（探出板边或全层净空，不铺铜不走线）
- [ ] 去耦电容靠近电源脚（先大后小）；**主要 IC 电源脚到同网络去耦电容目标 ≤ 2 mm，> 3 mm 已说明原因**（连接器/负载开关输入电容单独归类）；传感器远离热源；晶振靠芯片
- [ ] 层叠/网络类已确定：至少明确普通信号、细间距局部扇出、电源主干、差分（如有）的线宽/间距/过孔规则，不只用单一全局线宽
- [ ] **工艺下限自检（官方工艺表）**：线宽/线距 ≥3.5 mil（多层常规档）、过孔内径 ≥0.2 mm、**过孔外径 ≥0.45 mm（17.7 mil）**、过孔外径不大于所在焊盘短边（非 HDI 禁止 via-in-pad）、阻焊字符 ≥6 mil/32 mil；不达标先改孔/改封装或拿到工厂书面确认，不靠“打样可能放过”赌
- [ ] 记录证据：`board.outline_mm`、`board.mounting_holes`、`board.connectors_on_edge`、`board.antenna_keepout`、`board.decoupling_near_pins`

### 布线（→ 检查点 `routed`）
- [ ] 先关键后一般：电源主干、时钟/USB 差分先布或约束，连接器旁阻容按真实引脚对位，再自动布线
- [ ] 自动布线按 `autoroute-spec.md`：统一用 `wishboard lceda autoroute`（默认先建 `pre_autoroute` 检查点）；作业轮询/停滞/超时取消由驱动处理
- [ ] 看 `artifacts/autoroute.json`：`status == pass`（作业 `completed`，DRC `passed` 且无 `incomplete`，飞线 `after.ratlines == 0`，PCB 网络数 > 0）；`partial/failed` 不得声称布通，按规范重试/回退/手工修
- [ ] **最终布线证据只认一条**：未人工改铜时看 `autoroute.json` 的 `pass`；做过人工补铜/后处理后**禁止再跑 `autoroute --mode keep`**，改用只读 `wishboard lceda measure` 落盘 `artifacts/route_measure.json`，确认 `status == pass`（飞线 0、DRC 0、网络数 > 0、非只读操作不改铜）
- [ ] 线宽分级达标（核对 `tracks.min_width_mil / max_width_mil` 与 `widths_mil`）；电源主干加粗、细间距扇出只做短段
- [ ] **走线几何达标**：所有走线段方向为 45° 的整数倍（0°/45°/90°/135°…），折线优先 45° 转向，无 90° 直角/锐角折点、任意角斜线、<2mil 碎线与悬空死端；布完/清理后复跑 `wishboard lceda layout-check`，核对 L6 `布线角度（45° 整数倍）` 与 L7 `转角`（直角/回勾 0、软折清零）pass，并看 `pcb.png` 放大复核
- [ ] **走线观感达标（美化/重排时必查，`pcb-playbook.md` §走线美化）**：成稿段数不多于原板（拆碎即不合格）；开阔区无碎步阶梯（<7.5mil 短段只在焊盘扇出内）；90° 折点只剩那些「倒角即违反间距」的夹缝位，并在交付说明里逐条点名；跨链自碰撞复检做过（新几何自身当障碍复检，冲突链已回退）；L6 是在**写回保存后的真实几何**上跑过（EDA 合并同向线段会引入 1–3° 微偏，需按过孔端吸附重写）；间距阈值先用原板自校准，最终以真 DRC 为准
- [ ] **覆铜验收**：底层 GND 覆铜已重建铜区并回读 `pours/poured_count`，地平面未被电源长走线切槽，净空区/连接器/安装孔禁布区不覆铜；低密度双面板默认底层整面 GND + 顶层走线，双面实心铺铜须确认预览可读；SMD GND 有短桩+过孔下地，连接器外壳地焊盘已并入地；THT 地焊盘热焊盘回读 `Divergent`
- [ ] 打开 `artifacts/pcb_autoroute.png` / `pcb.png` 目视检查：走线角度与几何（45° 整数倍、无直角/锐角、无碎线死端）、电源线宽、绕远、瓶颈、孤岛/天线 stub、净空、丝印（按键/接口/极性标识）；并放大确认走线没有穿过连接器本体/机械槽孔、开关/按键中心（DRC 可能不报），**连接器同网络的多焊盘/外壳脚全部连通（无飞线、无 `No Connection`）**；旋转 180° 器件的位号已复核未倒置，丝印不被走线/过孔穿过、不越出板边/圆角；覆铜后放大看热焊盘/地连接与铜皮孤岛
- [ ] 记录证据：`board.trace_widths_ok`、`board.connectors_on_edge`（如布局有调整）；`autoroute.*` 由驱动自动写入初始自动布线结果，人工后处理结果以 `route_measure.json` 为准

### DRC（→ 检查点 `drc_clean`）
- [ ] 激活 PCB 等待就绪后跑详细 DRC：`state == passed`、`totalCount == 0`、`failedItems == 0`；抛 `INCOMPLETE_RESULT` 视为未通过并标 `incomplete=true`
- [ ] 原理图↔PCB 网表比对 0 处不符，且两边网络数一致且大于 0（Protel2 文本按网络-引脚对比）
- [ ] `wishboard lceda evidence` 自动写入 `erc.* / drc.* / netlist.*`，并落盘 `artifacts/sch_netlist_p*.net` 与 `pcb_netlist.net`

### 导出与 BOM（→ 检查点 `exported`）
- [ ] `wishboard lceda export` 导出到 `artifacts/`：`gerber.zip`、`bom.csv`、`pick_and_place.csv`、`pcb_netlist.net`、`pcb_doc.pdf`、`pcb.png`、`schematic.png`（多页可能为 `schematic.zip`）、`bom_summary.json`；需要时加 `--3d` 导出 `pcb_3d.step`
- [ ] 交付给用户打开的工程先 `wishboard lceda close`，再复制到**全新导出目录**（不要覆盖用户 EDA 仍打开的旧路径）；确认 `.eprj3` 只有一套 board/schematic/sheet/pcb，`PCB1.epcb2`/`P1.esch2` 内部 UUID 与索引一致，并复制副本重开验证
- [ ] 渲染图已复制到 `screenshots/` 并完成目视检查（`artifacts/autoroute.json` 的截图与导出图一致）
- [ ] BOM：料号可查、无缺货、关键料有替代料、成本不超预算（`bom.csv` 是 UTF-16LE 制表符文本，看 `bom_summary.json` 更稳）
- [ ] 记录证据：`bom.all_lcsc`、`bom.unavailable`、`bom.alternatives`、`bom.cost_cny`、`bom.budget_cny`
- [ ] QA 报告 `order_ready = 是`；付款下单交给用户

### 下单后（D5，实板）
- [ ] 实板焊接上电、下载程序、功能点亮，留档照片/串口日志
- [ ] 记录证据：`bringup.lit = true`、`bringup.note`

## 2. 校验证据 `verification.json` 字段对照

文件位置：`.wishboard/runs/<run_id>/verification.json`（由 `wishboard qa record` 或 MCP `qa.record` 深合并写入；D3 由 `lceda evidence` 自动写入）。格式示例见 `kb/verification.example.json`（数值仅示意，**必须填实际采集到的结果**）。

| 规则 | 字段 | 判定 | 从哪里采集 |
|---|---|---|---|
| D1 | `board.usb_cc_pulldown_5k1` | 规格含 USB-C 受电/锂电时须 `true` | 原理图核对：CC1/CC2 各一颗 5.1kΩ 下拉 |
| D1 | `board.lipo_charger_present` | 供电为 `li_ion_battery` 时须 `true` | 原理图核对充电管理电路 |
| D1 | `board.i2c_pullups_present` / `board.i2c_address_conflict` | 外设含 SHT3x / OLED 时：`true` / `false` | 原理图核对上拉与地址表 |
| D2 | `board.connectors_on_edge` | 须 `true` | PCB 布局核对连接器贴边、开口朝外、本体不出板 |
| D2 | `board.decoupling_near_pins` | 须 `true` | PCB 布局核对去耦电容与电源脚距离 |
| D2 | `board.trace_widths_ok` | 须 `true` | PCB 核对电源/大电流线宽是否达分级 |
| D2 | `board.mounting_holes` | 按 spec 安装方式：2x_m2.5→≥2，4x_m2.5→≥4，4x_m3→≥4，no_holes 不查 | PCB 对象统计安装孔数量 |
| D2 | `board.antenna_keepout` | 主控为 esp32_c3_mini / esp32_s3 时须 `true` | PCB 核对天线净空区无铜无走线 |
| D2 | `board.outline_mm` | `[宽, 高]`，排序后均不超过 spec 尺寸上限 | PCB 板框尺寸读回 |
| D3 | `erc.errors` | 须 `0` | 自动采集：`wishboard lceda evidence`（底层行为见 `lceda-api-notes.md`） |
| D3 | `drc.errors` / `drc.incomplete` | 须 `0` / 非 `true`（`state=passed, failedItems=0`） | 自动采集：驱动详细 DRC；异常降级必标 `incomplete` 且 `errors≥1`（接口见 `lceda-api-notes.md`） |
| D3 | `netlist.sch_nets` / `netlist.pcb_nets` / `netlist.mismatches` | 两数相等且 >0；`mismatches == 0` | 自动采集：激活原理图页后取 `Protel2` 网表与 PCB `Protel2` 网表，按网络-引脚集合比对 |
| D4 | `bom.all_lcsc` / `bom.unavailable` / `bom.alternatives` | `true` / 空列表 / 真值 | 立创商城料号核对 |
| D4 | `bom.cost_cny` / `bom.budget_cny` | 成本 ≤ 预算（预算缺省取 spec 档位上限） | BOM 成本核算 |
| D5 | `bringup.lit` / `bringup.note` | `true` 才 pass；缺省 warn（不阻塞下单就绪） | 实板点亮人工留档 |

> D1/D2 是**规格驱动最小规则集**，不是全电路自动验证：未触发的规则不检查，超出范围的电路正确性仍需对照手册/参考设计逐项核对，并在 `qa.record` 之外如实说明。

## 3. 记录与查看

```bash
# 打开工作区工程（骨架 .eprj3 + headless 会话；会话 ID 记入运行状态）
wishboard lceda init

# D3 自动取证（ERC / PCB DRC / Protel2 网表比对）→ 直接合并进 verification.json
wishboard lceda evidence

# 按规范自动布线并量化（默认创建 pre_autoroute 检查点）→ artifacts/autoroute.json
wishboard lceda autoroute --mode keep

# 人工后处理后的只读量测（不改铜、不启动自动布线）→ artifacts/route_measure.json
wishboard lceda measure

# 导出制造文件 + 渲染图（PNG 同步 screenshots/）
wishboard lceda export

# 关闭本次运行会话（回滚前也必须先关闭，rollback 命令会自动处理）
wishboard lceda close

# 写入/合并其余证据（D1/D2/D4/D5，可分批）
wishboard qa record evidence.json

# 生成 QA 报告：Q1–Q6 留档检查 + D1–D5 证据检查
wishboard qa report
```

MCP 侧车：`lceda.init` / `lceda.tree` / `lceda.evidence` / `lceda.export` / `lceda.autoroute` / `lceda.close`；`qa.record`（参数 `evidence` 为 JSON 对象）、`qa.verify`（看门狗 + QA 报告）。`measure` 为 CLI 专用。

判定口径：

- 证据缺失 → `warn`（不假装通过）；证据显示未达标 → `fail`；
- `overall`：全部 `pass` 才是 `pass`，任一 `fail` 为 `fail`，否则 `warn`；
- `order_ready`：定级 A 且 Q1–Q6、D1–D4 全 `pass`，且 D5 不是 `fail`（D5 缺省 `warn` 不阻塞下单；一旦实板验证失败为 `fail` 则阻塞）。

## 4. 规范 → 检查对照

| 规范位置 | 内容 | 对应自动检查 |
|---|---|---|
| `skill/SKILL.md` | 施工纪律（查文档、写后等屏障、分批、读回 value、失败回退、看效果再收工、自动布线按规范） | 看门狗 + Q1/Q4；纪律靠模型遵守 |
| `references/schematic-playbook.md` | 原理图版面、分块按功能/可读性（不设块数上限）、按需多页、显式 NC、逐块画法、ERC 修复、PNG 自检 | `circuit.validate_ir`（`blocks`/`no_connects` 结构）+ D1 + D3(`erc`) + 目视记录 |
| `references/pcb-playbook.md` | 结构先行、布局、DFA/SMT、去耦距离目标、网络类线宽、45° 走线几何、地缝合、DRC、导出与渲染图自检 | D2 + D3(`drc`/`netlist`) + D4(`bom`) + `layout-check` L1–L10 + 目视记录 |
| `references/autoroute-spec.md` | 自动布线参数/轮询取消、衡量口径、分级与回退、视觉自检清单 | `autoroute.*` / `route_measure.*` 实测摘要 + `artifacts/autoroute.json` / `route_measure.json`；不替代 D3 |
| `references/checklists.md` | 阶段验收与证据记录 | D1–D5 全量 + 自动取证入口 |
| `references/lceda-api-notes.md` | 4.1.128 EDA API 行为备忘与坑（按需读，签名现查 `doc api`） | 无自动检查；用于直接写 Source API / 排查异常 |
| `docs/reference-candis-s31.md` | 立创·Candis-ESP32S31 官方开发板参考校准（多页/6 层实测指标与局限） | 经验参考；不直接作为自动规则或硬阈值 |
| `examples/usb_c_3v3_breakout/` | 第二块端到端验证板示范（外部 IR、USB-C/LDO/LED/按键/排针、自动布线限界与后处理脚本） | 可复现 `board_ir.json` + `postroute_polish.py`；实测数据见目录 README |
| `kb/rules.json` | 规则编号、check_type、阈值说明 | `qa.py` 按编号实现 |

新增一条规范时先问：**能不能变成一条自动检查？** 能离线几何/文档判定的进 `wishboard/layout.py` + `layout-check`（如 L1–L6）并写测试；需结合 `verification.json` 证据的进 `kb/rules.json` + `wishboard/qa.py` 并写测试；不能（审美、经验）才留在 playbook 里当技巧。只有经过多块板验证才会成为共性的内容，才写进通用规范；单板一次性的调试数据留在 example README / 运行记录，不写进通用规范。