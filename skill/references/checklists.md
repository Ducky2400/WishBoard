# 阶段检查清单与校验证据（checklists）

本册在 **各阶段收尾、导出前、下单前** 读取。清单里的编号对应 `kb/rules.json`；能自动判定的规则由 `wishboard qa report` / MCP `qa.verify` 检查，证据写在本次运行目录的 `verification.json`。

## 1. 阶段清单

### 规格确认（进入生成前）
- [ ] BoardSpec 的 A 类必答字段全部确定（用户回答或明确接受推荐默认值，`source=user|default` 可追溯）
- [ ] 无阻塞冲突（C1、C2 清零）；`wishboard spec check spec.json` 通过
- [ ] 已定级 A / B / C（`drive.set_grade` / `wishboard grade`），定为 A 才对外说「可下单」

### 原理图（→ 检查点 `schematic_built`）
- [ ] 网络命名表、位号段已统一；位号无重复；跨页用网络标签或端口
- [ ] 电源树每路有来源、电压、电流估算、去耦电容
- [ ] 适用时：USB-C 双 CC 5.1kΩ 下拉；锂电充电管理电路；I2C 上拉（整条总线一组）且地址无冲突
- [ ] 未用引脚已处理（NC / 接固定电平），无未解释悬空输入
- [ ] 关键计算写进注释（LDO 功耗、LED 限流、充电电流设定电阻）

### ERC（→ 检查点 `erc_clean`）
- [ ] ERC 0 errors；warnings 逐条说明或修掉
- [ ] 记录证据：`erc.errors`、`erc.warnings`、`erc.source`

### 布局（→ 检查点 `pcb_placed`）
- [ ] 器件数、网络数与原理图一致（迁移后先核对再继续）
- [ ] 板框不超尺寸上限；安装孔数量/孔径/位置正确，孔周围禁布
- [ ] 连接器靠边、开口朝外；大件先摆定
- [ ] 无线模组天线净空（探出板边或全层净空，不铺铜不走线）
- [ ] 去耦电容靠近电源脚（先大后小）；传感器远离热源；晶振靠芯片
- [ ] 记录证据：`board.outline_mm`、`board.mounting_holes`、`board.connectors_on_edge`、`board.antenna_keepout`、`board.decoupling_near_pins`

### 布线（→ 检查点 `routed`）
- [ ] 先关键后一般：电源主干、时钟/USB 差分先布或约束，再自动布线
- [ ] 自动布线作业完成后等画布一致 / 落盘屏障，再审查线宽、绕线与孤岛
- [ ] 线宽分级达标；GND 覆铜 + 缝合过孔；净空区不覆铜
- [ ] 记录证据：`board.trace_widths_ok`、`board.connectors_on_edge`（如布局有调整）

### DRC（→ 检查点 `drc_clean`）
- [ ] PCB DRC 0 errors；warnings 逐条说明或修掉
- [ ] 原理图↔PCB 网表比对 0 处不符，且两边网络数一致且大于 0
- [ ] 记录证据：`drc.errors`、`drc.warnings`、`netlist.sch_nets`、`netlist.pcb_nets`、`netlist.mismatches`

### 导出与 BOM（→ 检查点 `exported`）
- [ ] Gerber、BOM、坐标文件、3D / 渲染图导出到 `artifacts/`
- [ ] BOM：料号可查、无缺货、关键料有替代料、成本不超预算
- [ ] 记录证据：`bom.all_lcsc`、`bom.unavailable`、`bom.alternatives`、`bom.cost_cny`、`bom.budget_cny`
- [ ] QA 报告 `order_ready = 是`；付款下单交给用户

### 下单后（D5，实板）
- [ ] 实板焊接上电、下载程序、功能点亮，留档照片/串口日志
- [ ] 记录证据：`bringup.lit = true`、`bringup.note`

## 2. 校验证据 `verification.json` 字段对照

文件位置：`.wishboard/runs/<run_id>/verification.json`（由 `wishboard qa record` 或 MCP `qa.record` 深合并写入）。格式示例见 `kb/verification.example.json`（示例数值仅示意，**必须填实际采集到的结果**）。

| 规则 | 字段 | 判定 | 从哪里采集（签名以 `doc api` 为准） |
|---|---|---|---|
| D1 | `board.usb_cc_pulldown_5k1` | 规格含 USB-C 受电/锂电时须 `true` | 原理图核对：CC1/CC2 各一颗 5.1kΩ 下拉 |
| D1 | `board.lipo_charger_present` | 供电为 `li_ion_battery` 时须 `true` | 原理图核对充电管理电路 |
| D1 | `board.i2c_pullups_present` / `board.i2c_address_conflict` | 外设含 SHT3x / OLED 时：`true` / `false` | 原理图核对上拉与地址表 |
| D2 | `board.connectors_on_edge` | 须 `true` | PCB 布局核对连接器是否贴边、开口朝外 |
| D2 | `board.decoupling_near_pins` | 须 `true` | PCB 布局核对去耦电容与电源脚距离 |
| D2 | `board.trace_widths_ok` | 须 `true` | PCB 核对电源/大电流线宽是否达分级 |
| D2 | `board.mounting_holes` | 按 spec 安装方式：2x_m2.5→≥2，4x_m2.5→≥4，4x_m3→≥4，no_holes 不查 | PCB 对象统计安装孔数量 |
| D2 | `board.antenna_keepout` | 主控为 esp32_c3_mini / esp32_s3 时须 `true` | PCB 核对天线净空区无铜无走线 |
| D2 | `board.outline_mm` | `[宽, 高]`，排序后均不超过 spec 尺寸上限 | PCB 板框尺寸读回 |
| D3 | `erc.errors` | 须 `0` | 原理图 ERC（如 `SCH_Drc.check`） |
| D3 | `drc.errors` | 须 `0` | PCB DRC（如 `PCB_Drc.check(true,false,false)`） |
| D3 | `netlist.sch_nets` / `netlist.pcb_nets` / `netlist.mismatches` | 两数相等且 >0；`mismatches == 0` | 原理图↔PCB 网表比对 |
| D4 | `bom.all_lcsc` / `bom.unavailable` / `bom.alternatives` | `true` / 空列表 / 真值 | 立创商城料号核对 |
| D4 | `bom.cost_cny` / `bom.budget_cny` | 成本 ≤ 预算（预算缺省取 spec 档位上限） | BOM 成本核算 |
| D5 | `bringup.lit` / `bringup.note` | `true` 才 pass；缺省 warn（不阻塞下单就绪） | 实板点亮人工留档 |

> D1/D2 是**规格驱动最小规则集**，不是全电路自动验证：未触发的规则不检查，超出范围的电路正确性仍需对照手册/参考设计逐项核对，并在 `qa.record` 之外如实说明。

## 3. 记录与查看

```bash
# 写入/合并证据（可分批：先 ERC，再 DRC/网表，再 BOM）
wishboard qa record evidence.json

# 生成 QA 报告：Q1–Q6 留档检查 + D1–D5 证据检查
wishboard qa report
```

MCP 侧车：`qa.record`（参数 `evidence` 为 JSON 对象）、`qa.verify`（看门狗 + QA 报告）。

判定口径：

- 证据缺失 → `warn`（不假装通过）；证据显示未达标 → `fail`；
- `overall`：全部 `pass` 才是 `pass`，任一 `fail` 为 `fail`，否则 `warn`；
- `order_ready`：定级 A 且 Q1–Q6、D1–D4 全 `pass`，且 D5 不是 `fail`（D5 缺省 `warn` 不阻塞下单；一旦实板验证失败为 `fail` 则阻塞）。

## 4. 规范 → 检查 对照

| 规范位置 | 内容 | 对应自动检查 |
|---|---|---|
| `skill/SKILL.md` | 施工纪律（查文档、写后等屏障、分批、读回 value、失败回退） | 看门狗 + Q1/Q4；纪律靠模型遵守 |
| `references/schematic-playbook.md` | 原理图版面、逐块画法、ERC 修复 | D1 + D3(`erc`) |
| `references/pcb-playbook.md` | 结构先行、布局、线宽分级、DRC、导出 | D2 + D3(`drc`/`netlist`) + D4(`bom`) |
| `references/checklists.md` | 阶段验收与证据记录 | D1–D5 全量 |
| `kb/rules.json` | 规则编号、check_type、阈值说明 | `qa.py` 按编号实现 |

新增一条规范时先问：**能不能变成一条 QA 检查？** 能就进 `kb/rules.json` + `wishboard/qa.py` 并写测试；不能（审美、经验）才留在 playbook 里当技巧。