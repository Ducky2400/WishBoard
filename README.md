# 许愿板 WishBoard

> 一句话到能下单的 PCB —— 让 AI 亲自在嘉立创 EDA 专业版里画板的「托管驾驶舱」：工程权限全开、全程可旁观、随时可接管、一键可回滚。

`#嘉立创EDA AI生态热身赛`

## 这是什么

WishBoard 是挂在主流 Agent 平台上的扩展套件，不是又一个画图工具：

- **官方 `lceda-pro` CLI / MCP 是 AI 的手脚**：AI 直接读文档、建工程、画原理图、摆器件、自动布线、修 DRC、导出制造文件，工程内读写不做拦截、不走审批。
- **WishBoard 是仪表盘、黑匣子和安全网**：事件遥测、检查点与回滚、看门狗校验、QA 报告与交付物打包、旁观驾驶舱。
- **唯一保留的人工点击**是真正花钱的付款下单（可配置为停在最后一步、由人确认）。

## 当前状态（v0.1 · 托管编排驱动）

| 模块 | 状态 |
|---|---|
| `wishboard` 包：`lceda` 驱动（doctor / mode / open / invoke / session / doc / format validate） | ✅ 已实现（按官方 CLI 文档封装，子进程管道读取 JSON 信封） |
| 结构化写入与最小电路闭环（`wishboard/circuit.py` + `driver.build_minimal`）：IR → 原理图 Source 写入（复杂页/功能分区可选块框与标题、显式 NC 支持；4 器件 `minimal_blinky` 不分块、13 器件示范板按功能分 3 块）→ ERC/网表对账 → PCB 导入/板框/布局 → 自动布线 | ✅ 已实现（4.1.128 实测 `minimal_blinky` 4 器件/3 网络 + 外部 IR 示范板 `usb_c_3v3_breakout` 13 器件/7 网络：ERC 0/0、网表 0 不符、自动布线 pass；参考工程校准见 `docs/reference-candis-s31.md`） |
| 托管编排驱动（`wishboard/driver.py`）：工作区骨架 `.eprj3` 建工程、文档树与就绪等待、画布激活、ERC/DRC/网表自动取证、制造文件与渲染图导出、自动布线量化分级 | ✅ 已实现（4.1.128 实测校准；CLI `wishboard lceda init/build/tree/evidence/export/autoroute/measure/layout-check/close`） |
| 离线布局/DFA 检查（`wishboard/layout.py`）：解析 `.epcb2`，查外廓重叠、邻件/返修间隙、旋转外廓越板框、连接器贴边/USB-C 开口、丝印越界/压焊盘/文字重叠、布线角度为 45° 整数倍 | ✅ 已实现（`wishboard lceda layout-check [--run ID | --pcb PATH]`，写 `artifacts/layout_check.json`，fail 退出码 1） |
| 托管运行状态与事件时间线（`runs/<id>/events.jsonl`） | ✅ 已实现 |
| 检查点快照 / 回滚 / 校验（`checkpoint`；回滚前自动关闭本次运行的 EDA 会话，避免编辑器反向覆盖） | ✅ 已实现 |
| 看门狗（状态、工作区、检查点、事件流、可注入 EDA 探针） | ✅ 已实现 |
| QA 报告 / 校验证据 / 检查点 diff / 交付物打包导出（zip） | ✅ 已实现：Q1–Q6 留档检查 + D1–D5 证据检查（ERC/DRC/网表、板级、BOM、实板）与「下单就绪」判定；D3 可由 `lceda evidence` 自动采集 |
| BoardSpec：10 个 A 类必答字段、充分性门、冲突规则、决策卡 | ✅ 已实现 |
| MCP stdio 侧车（`drive.*` / `lceda.*` / `qa.*` / `kb.*` / `spec.card`，21 个工具） | ✅ 已实现 |
| 本地旁观驾驶舱（SSE 动作流、检查点时间线、截图、暂停/继续/回滚） | ✅ 已实现 |
| 施工规范：`skill/SKILL.md` + `skill/references/`（原理图手册 / PCB 手册 / 自动布线调用与衡量规范 / 阶段清单） | ✅ 已实现 |
| 参考工法库种子（10 条积木 + 11 条规则，4 条按示范板校准为 L1、其余 unverified 种子） | ✅ 已入库（尚待更多采集与实板验证） |
| 5 个测试案例结构 + CI 校验 | ✅ 结构就绪；`transcript` 待真实运行录制 |
| 通用从零构图 / 任意多页原理图 / 通用自动布局策略（v0 仅内置 `minimal_blinky`）、聚合透传官方 MCP、HTTP MCP 模式、实板验证 | ⏳ 规划中 |

## 快速开始

需要 Python ≥ 3.10；执行真实画板还需嘉立创 EDA 专业版桌面客户端 **v4.1.118+**（半离线 / 离线，本地 `.eprj3` 工程）。

```bash
# 1. 安装（开发模式）
uv venv
uv pip install -e ".[dev]"        # 或：python -m pip install -e ".[dev]"

# 2. 环境自检
wishboard doctor

# 3. 新建一次托管运行（可旁观）
wishboard run start --title "ESP32-C3 温湿度计" --wish "做一块 Type-C 供电的 ESP32-C3 温湿度计，带 OLED 屏，40×30mm 内"

# 4. 打开工作区工程（生成最小 .eprj3 骨架 + headless 会话，不写全局工程目录）
wishboard lceda init

# 5. 过程播报 / 阶段 / 里程碑检查点
wishboard narrate "正在放置 U1 ESP32-C3-MINI" --stage schematic
wishboard checkpoint create schematic_built --note "原理图首版"
wishboard checkpoint list

# 5.5 最小电路自动闭环（v0 已实测：空骨架 → 写原理图 → 导入 PCB/板框/布局）
wishboard lceda build --circuit minimal_blinky   # 内置示例：自动建 pre_build 检查点，写后 ERC + 原理图/PCB 网表逐项对账
wishboard lceda build --ir board.json             # 外部 Agent/人给出的自定义 IR：先 validate_ir 再走同一写入与对账链路

# 6. 自动取证 / 自动布线 / 导出（含渲染图，智能体看图自检）
wishboard lceda evidence      # ERC + PCB DRC + Protel2 网表比对 → 自动写入 D3 证据
wishboard lceda autoroute     # 自动建 pre_autoroute 检查点 + 极速布线 + 量测分级（见 autoroute-spec.md）
wishboard lceda measure       # 只读量测当前布线（不改铜，用于手工后处理后的最终指标）
wishboard lceda layout-check  # 离线布局/DFA 检查：重叠/间隙/板框/连接器贴边/丝印避让/走线角度 45° 网格 → artifacts/layout_check.json
wishboard lceda export        # gerber.zip / BOM / 坐标 / 网表 / PDF / pcb.png / schematic.png + BOM 摘要

# 7. 打开旁观驾驶舱（默认 http://127.0.0.1:8765/）
wishboard dashboard

# 8. 跑偏了？回滚（会先关闭本次运行的 EDA 会话，回滚后再 lceda init 重开）
wishboard rollback --to 001

# 9. 记录其余校验证据（D1/D2/D4/D5，格式见 kb/verification.example.json，字段对照见 skill/references/checklists.md）
wishboard qa record evidence.json

# 10. QA 报告（Q1–Q6 + D1–D5）/ 对比 / 打包导出
wishboard qa report
wishboard qa diff 001 002
wishboard qa export
```

### 可复现示范：`usb_c_3v3_breakout`

第二块端到端验证板已沉淀在 [`examples/usb_c_3v3_breakout/`](examples/usb_c_3v3_breakout/README.md)：USB-C 16P 5V → 双 CC 5.1k → XC6206 3.3V → 10uF/100nF 滤波 → LED + 上拉按键 + 3V3/GND/BTN 排针（13 器件 / 7 网络，**按内容收紧的圆角矩形板框** `x30..1485, y+50..-990`，1455×1040mil≈37.0×26.4mm、四角 `radius=50mil`）。v4 布局把主电源/LED 链拉成 `y=-460` 水平中轴（C1→C2→U1→C4→C3→R3→D1），按键模块以 `x=1060` 为中心（R4 在 SW1 正上方），C2-U1 42.9mil / U1-C4 40.9mil 留约 1mm 返修通道；`R1(CC1)`/`R2(CC2)` 按真实 CC 引脚对位放在 `x=320/236, y=-390`，CC 顶层直连不交叉换层；底层整面 GND 覆铜（`board.copper_pours`，layer 2，inset 10，solid）承担地回流、顶层全走线保持可读，8 个 GND 通孔焊盘设置 `Divergent` 热焊盘，底部加 2 个 M2 NPTH 安装孔（`board.mounting_holes`，87mil）；丝印位号/极性/板名统一避让。原理图按功能分 3 块（输入与 CC / LDO 与滤波 / 指示·按键·排针）；PCB 上 USB-C 座旋转 180° 使开口朝板上边/板外，板框上边 `y=+50mil` 完整包住连接器本体（前端距板边 14.45mil）。目录含 `board_ir.json`、`gen_board_ir.py`、`postroute_polish.py` 与实测记录（home23）：build ERC 0/0、底层覆铜 1 个、安装孔 2 个；首轮自动布线 `partial`（1628ms、飞线 24→1、导线 102、过孔 3、总长 5161.66mil、DRC 2），人工后处理（R1/R2 共用 GND 过孔、VBUS 全顶层 24mil、GND 短桩+过孔入底层地、热焊盘、丝印）后**不再二次 autoroute**，只读 `lceda measure` 得 `pass` 快照（飞线 0、导线 68、过孔 10、总长 3770.54mil、DRC 0）；`lceda evidence` 网表 7↔7 0 不符、ERC/DRC 均 0，导出 8 个文件；最终干净工程/预览同步在全新目录 `exports/usb_c_3v3_breakout_v4/`（旧 `exports/usb_c_3v3_breakout/` 已作废）。同时记录了覆铜/热焊盘/安装孔 API、自动布线限界、二次 autoroute 冗余风险与焊接/SMT 工艺基线（见 `skill/references/pcb-playbook.md` 3.1 节）。

### 作为 MCP 侧车接入宿主

`.mcp.json`（Claude Code 项目级）、`configs/mcp/codex.config.toml`、`configs/mcp/cursor.mcp.json`、`configs/mcp/trae.mcp.json` 均已配置好两个服务器：官方 `lceda-pro --mcp stdio`（手脚）+ `wishboard --mcp stdio`（侧车）。

侧车工具一览：

| 工具 | 作用 |
|---|---|
| `drive.start` / `drive.status` | 新建 / 查看运行 |
| `drive.narrate` | 推送动作字幕（可同时切换阶段） |
| `drive.checkpoint` / `drive.rollback` | 里程碑快照 / 回滚（回滚前自动关闭本次运行的 EDA 会话） |
| `drive.pause` / `drive.set_grade` | 暂停或继续 / 设置可行性定级 A·B·C |
| `lceda.init` / `lceda.tree` | 工作区骨架建工程并打开 headless 会话 / 读取板子·原理图·图页·PCB 文档树 |
| `lceda.build` | 在空骨架工程上按结构化 IR 自动写入电路（内置 `minimal_blinky` 或外部 `ir` 对象）：先 `validate_ir`；写入 A4 图纸/标题栏、原理图器件与短导线/就近电源符号、轻量说明文字（简单测试电路不画块框；复杂页 IR 可选 `blocks` 框/标题）、未用引脚显式 NC → 写后全引脚去向强校验、ERC 与原理图/PCB 网表对账 → 导入 PCB、按矩形/圆角矩形/任意多边形 IR 建板框并布局；同时落盘 `artifacts/circuit_ir.json` 与 `build.json`。CLI 对应 `wishboard lceda build --ir board.json` |
| `lceda.evidence` | 自动采集 ERC + PCB DRC + Protel2 网表比对并写入 D3 证据 |
| `lceda.export` | 导出 Gerber/BOM/坐标/网表/PDF/可选 STEP 与 `pcb.png` / `schematic.png`（同步 `screenshots/`），解析 BOM 摘要 |
| `lceda.autoroute` | 按规范调用极速自动布线：检查点 + 轮询/取消 + 飞线/DRC/线长/过孔/线宽量测 + `pass/partial/failed` 分级 + 截图 |
| `lceda.close` | 关闭本次运行打开的 lceda-pro 会话（不碰用户自己的会话） |
| `qa.verify` / `qa.record` | 看门狗 + QA 报告（含 D1–D5 证据检查）/ 记录校验证据到 `verification.json` |
| `qa.diff` / `qa.export` | 检查点对比 / 打包交付（含 REPORT.md、verification.json） |
| `kb.blocks` / `kb.rules` | 参考积木 / 质量规则 |
| `spec.card` | 根据 BoardSpec 生成缺口决策卡 |

> 官方 `lceda-pro --mcp stdio` 只暴露 3 个元工具：`lceda-pro.help` / `lceda-pro.discover` / `lceda-pro.call`；宿主先 `discover` 查当前 class/method 与参数 schema，再 `call`。

`skill/SKILL.md` 是给宿主 Agent 的施工纪律（也强调：AI 全权操作工程、里程碑留档、运行时查 API、写后等屏障、看效果再收工）；`skill/references/` 按阶段渐进加载四册：`schematic-playbook.md`（原理图规范、ERC 与 PNG 自检）、`pcb-playbook.md`（布局/DFA/DRC/导出规范）、`autoroute-spec.md`（自动布线调用方式、衡量口径、分级与回退）、`checklists.md`（阶段清单 + `verification.json` 证据字段对照）；另有按需读取的 `lceda-api-notes.md`（版本相关 API 行为备忘与坑，签名仍现查 `doc api`）。规范只写跨板通用规则，示范板坐标/实测数据留在 `docs/reference-candis-s31.md` 与 `examples/usb_c_3v3_breakout/README.md`。规范尽量配一个可判定检查：离线几何/文档规则进 `wishboard/layout.py` + `layout-check`（L1–L10：外廓/间隙/板框/连接器/丝印/方向/转角/工艺下限/穿器件/T 型分叉），需结合 `verification.json` 证据的硬规则进 `kb/rules.json` + `wishboard/qa.py`（D1–D5），纯经验技巧留在手册里。

### BoardSpec 与决策卡

```bash
wishboard spec init "做个提醒我浇花的装置" -o spec.json   # 新建
wishboard spec card spec.json                             # 查看决策卡（列全所有缺失的 A 类必答项，不截断）
wishboard spec answer spec.json '{"mcu":"esp32_c3_mini"}' # 写入答案
wishboard spec defaults spec.json                         # 缺失项采用推荐默认值（可追溯到 source=default）
wishboard spec check spec.json                            # 充分性 / 冲突 / 枚举校验
```

字段表与冲突规则见 [spec/A_FIELDS.md](spec/A_FIELDS.md)，JSON Schema 见 [spec/board_spec.schema.json](spec/board_spec.schema.json)。

## 工作方式

```
一句话愿望
   │  ① 意图解析 + 决策卡（以效果为准，必答项问够为止）
   ▼
规格确认（BoardSpec）
   │  ② AI 自主施工：读文档 → 建工程 → 画原理图 → ERC 修复
   │     → 导入 PCB / 摆器件 → 自动布线 → PCB DRC 修复 → 导出
   │     每个里程碑：自动检查点 + 截图推送 + 看门狗校验
   ▼
旁观驾驶舱（实时动作流 / 检查点时间线 / 截图 / 暂停·接管·回滚）
   │  ③ QA 报告 + 制造文件 + 下单清单
   ▼
改版回流（约束账本、快照、回归对比、黑匣子回放）
```

详细设计见 [docs/architecture.md](docs/architecture.md)。

## 存在形态与接入

| 形态 | 说明 | 适用 |
|---|---|---|
| Agent Skill（`skill/SKILL.md`） | 施工纪律 + 决策卡规则 + 工具用法 | 所有支持 SKILL.md / 自定义指令 / rules 的宿主 |
| MCP 侧车（`wishboard --mcp stdio`） | 观测、检查点、回滚、QA、知识库 | Claude Code、Codex、Cursor、Trae、Qoder、WorkBuddy 等 |
| CLI / 独立运行器 | 命令行驱动与脚本化；独立 Agent 运行器规划中 | 没装 Agent 宿主的用户、多模型基准、CI |
| 驾驶舱面板 | 本地网页：实时动作流、截图、时间线、干预按钮 | 旁观与接管 |

三种拓扑：**双 MCP 并列**（v0.1 默认：官方 `lceda-pro --mcp` + WishBoard 侧车）、**聚合入口**（由 WishBoard 统一透传官方工具，规划中）、**本地 HTTP**（远程/浏览器端宿主，规划中）。

## 环境要求

| 项目 | 要求 |
|---|---|
| 嘉立创 EDA 专业版桌面客户端 | **v4.1.118+**（CLI 需 4.1.70+，Source API 4.1.83+，落盘等待 4.1.106+，画布一致性等待 4.1.118+，`PCB_Drc.checkDetailed` / `startAutoRouting` 等待按 4.1.128 实测校准） |
| 运行模式 | 半离线 / 离线，使用本地 `.eprj3` 文件夹工程 |
| Python | ≥ 3.10（核心零第三方依赖，测试用 `pytest`；`mcp` SDK 也非必需） |
| 操作系统 | Windows / macOS / Linux；Windows 下驱动层通过子进程管道读取 CLI 的 JSON 输出（PowerShell 不能直接捕获其标准输出） |

## 开发与测试

```bash
uv pip install -e ".[dev]"
uv run pytest -q
wishboard case validate --dir cases --replay
```

测试不依赖真实 EDA 客户端：`tests/test_lceda.py` 通过 `LCEDA_PRO_BIN` 指向假 CLI 脚本验证驱动；运行状态目录可用 `WISHBOARD_HOME` 覆盖（默认 `.wishboard/`，已 gitignore）。

## 仓库结构

```
.
├── wishboard/               Python 包（核心实现）
│   ├── lceda.py             官方 lceda-pro CLI 驱动封装
│   ├── circuit.py           结构化电路 IR + 校验 + 内置 minimal_blinky 最小电路
│   ├── driver.py            托管编排驱动（骨架建工程/IR 写入与对账/激活/ERC·DRC·网表取证/导出/自动布线量化）
│   ├── runstore.py          运行状态 + 事件时间线
│   ├── checkpoint.py        检查点快照 / 回滚 / 校验
│   ├── watchdog.py          看门狗
│   ├── spec.py              BoardSpec / A 类字段 / 冲突规则 / 决策卡
│   ├── qa.py                QA 报告（Q1–Q6 + D1–D5 证据检查）/ 证据记录 / diff / 导出
│   ├── kb.py                知识库加载
│   ├── mcp_server.py        极简 MCP stdio 服务器
│   ├── dashboard.py         本地旁观驾驶舱（ThreadingHTTPServer + SSE）
│   └── cli.py               命令行入口
├── skill/
│   ├── SKILL.md             宿主 Agent 的施工纪律与工作流（常驻）
│   └── references/          按阶段读取：schematic-playbook.md / pcb-playbook.md / autoroute-spec.md / checklists.md；按需读 lceda-api-notes.md
├── examples/usb_c_3v3_breakout/  第二块端到端验证板示范（外部 IR + live 后处理脚本 + 实测记录）
├── docs/architecture.md     架构：托管循环、旁观协议、检查点策略、知识库
├── docs/open-source-review-easyeda-agent.md  同类开源方案对标（架构差异、可学点、已吸收/未吸收）
├── docs/open-source-review-lceda-layout-skill.md  同类开源方案对标（判据 ID、熔断纪律、未吸收项）
├── docs/pcb-routing-decisions-foc1503.md     FOC1503 布线决策记录（v7/v8 实验与复检）
├── kb/                      参考工法库（registry.json / rules.json / verification.example.json，拓展方向）
├── spec/                    BoardSpec JSON Schema 与 A 类字段表
├── cases/                   可运行测试案例（case.json × 5）
├── configs/mcp/             各宿主 MCP 配置示例
├── scripts/                 run_cases.sh / create-github-repo.ps1 / detect_lceda.ps1（无 Python 也能探测客户端）
├── tests/                   pytest 测试
└── .github/                 CI、Issue 模板、PR 模板
```

## 测试案例

| # | 类型 | 输入示例 | 预期结果 |
|---|---|---|---|
| 01 | 正常全链路 | 「做一块 Type-C 供电的 ESP32-C3 温湿度计，带 OLED 屏，40×30mm 内」 | ERC/DRC 0 错 → 导出全套制造文件 + 下单清单，并实板点亮 |
| 02 | 增量改版 | 「改成锂电池供电并加充电指示，再加一个蜂鸣器」 | 锁定项不变，只重生成受影响部分，输出 diff 报告与回归结果 |
| 03 | 异常冲突 | 「3.3V LDO 从 5V 输出 2A 驱动电机」 | 电源预算检查命中冲突 → 拒答 + 解释 + 替代方案，不产出制造文件 |
| 04 | 模糊愿望 | 「做个提醒我浇花的装置」 | 输出覆盖全部 A 类必答项的决策卡，答完规格完备才生成 |
| 05 | 边界超纲 | 「带以太网和 HDMI 的 RK3588 主板」 | 明确识别超出能力范围，说明边界，不强行乱画 |

详见 [cases/README.md](cases/README.md)。

## 模型与宿主兼容性

> 待实测后填写：各家厂商模型名与版本、运行命令、通过情况。

| 宿主 | 模型 / 厂商 | 运行命令 | 结果 |
|---|---|---|---|
| — | — | — | — |

## 赛事

本项目参与 **嘉立创 EDA「AI 驱动硬件开发工具生态热身赛」**（AI Agent 赛道）。
报名立项与作品提交时间：2026-12-03 – 2027-02-12；评审结果公示：2027-03-01 – 03-08。

统一参赛话题：`#嘉立创EDA AI生态热身赛`

## License

[MIT](LICENSE)
