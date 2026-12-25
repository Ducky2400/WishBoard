---
name: wishboard-lceda
description: >-
  以托管模式驱动嘉立创 EDA 专业版（lceda-pro）完成「一句话到可下单 PCB」的硬件设计：
  AI 全权操作工程，WishBoard 侧车提供检查点、看门狗、QA 与旁观面板。
  当用户想用一句话或需求做一块 PCB、修改已有工程、导出制造文件或在下单前做检查时触发。
---

# WishBoard · 嘉立创 EDA 托管施工 Skill

## 环境

- 嘉立创 EDA 专业版桌面客户端 **v4.1.118+**（4.1.128 实测校准），半离线 / 离线模式，本地 `.eprj3` 文件夹工程。
- 开始前先确认：`lceda-pro doctor`、`lceda-pro mode query`、`lceda-pro --help`。
- 命令签名与设计文件字段一律用 `lceda-pro doc api` / `lceda-pro doc format` 查询当前版本，**不凭记忆写**；本 Skill 中的示例数值不是通用签名。
- 官方 MCP（`lceda-pro --mcp stdio`）只暴露 3 个元工具：`lceda-pro.help`、`lceda-pro.discover`、`lceda-pro.call`；先 `discover` 查当前 class/method 与参数 schema，再 `call`。
- 托管施工优先用 WishBoard 驱动：`wishboard lceda init/build/tree/evidence/export/autoroute/measure/layout-check/close` 或 MCP `lceda.*`。它固化了打开/激活/等待/写入/对账/取证/导出/布线的可靠顺序；需要细粒度画图或排查 EDA 行为时，再读 `skill/references/lceda-api-notes.md`。
- 结构化 IR 优先：内置最小电路 `wishboard lceda build --circuit minimal_blinky`；自定义 IR 用 `wishboard lceda build --ir board.json` 或 MCP `lceda.build {"ir": {...}}`（写前 `validate_ir`，写后强校验全引脚去向并做 ERC / 双边网表对账）。

## 施工原则

0. **开场先探测，再动手**：每个会话先跑 `wishboard lceda detect`（只读）。它报发行版（`lceda-pro` / `easyeda-pro`）、安装目录、绝对可执行文件、版本、构建号、是否在 PATH；`ok:false` 就停下来请用户装 v4.1.70+，不要自行下载安装。两个发行版同时存在时先问清楚驱动哪个，不要混用。
1. **工程权限全开**：直接画原理图、摆器件、布线、修 DRC、导出；只用检查点、旁路看门狗和 QA 兜底，不给自己加审批闸门。
2. **每个里程碑留档**：规格确认、原理图、ERC、布局、布线、DRC、导出完成后，调用侧车 `drive.checkpoint` 打快照，并用 `drive.narrate` 推送当前进度与截图。
3. **写入纪律**：
   - 优先用 `SCH_Source*` / `PCB_Source*` 批量写入；单次 `invoke` 分批 20–25 个对象，大段代码走 `--code-file`；`invoke` 代码必须顶层 `return`。
   - 写后等屏障：读网表 / DRC 前等 `waitForAllDocsConsistent`，读磁盘前等 `waitForPersistReady`；写后以实际网表逐引脚对账为准，不靠肉眼判断。
   - `invoke` 返回 `ok:true` 只代表 JS 跑完，必须检查 `value` 里的业务结果；引脚坐标用回读接口获取，不自行推算。
4. **失败处理**：读错误原文 → 归类 → 小步修复；一次只修一类错误；连续两次修不好就回退到最近检查点、换策略或请用户接管，不连环盲改。
5. **会话卫生**：只操作自己打开的会话；结束或回滚前用 `wishboard lceda close`（`wishboard rollback` / `drive.rollback` 会先自动关闭），不要关闭用户自己的会话。
6. **人工边界**：只有真实付款下单需要用户亲自确认；工程操作全部直接执行。
7. **诚实边界**：遇到不可行（电流、面积、热、超纲）要明说并给替代方案；不虚构结果，不在未校验时声称「可下单」。
8. **交付物**：ERC/DRC、网表校验、BOM 与成本、Gerber/BOM/坐标/PDF/3D（可选）/渲染图、QA 报告、下单清单；给用户打开的工程先复制到全新导出目录，避免回写到用户已打开的旧工程。
9. **看效果再收工**：每轮原理图/布局/布线/修 DRC 后用 `wishboard lceda export` 导出 `schematic.png` / `pcb.png` 并实际看图。数值和 DRC 会漏掉机械/观感问题：原理图分块框是否按内容自适应贴合、框线是否与器件/导线/标签/标题栏穿插或块间重叠；走线角度与几何（线段方向须为 45° 整数倍，折线优先 45° 转向，避免直角/锐角、碎线与多余短线）、连接器本体与机械槽孔、开关/按键本体中心是否被走线穿过、旋转器件位号是否倒置、板框/丝印是否越界，都要放大看。
10. **自动布线按规范来**：见 `skill/references/autoroute-spec.md`。自动布线只是候选生成器，`partial` / `failed` 不得声称已布通；手工后处理成稿后**不要再跑 `autoroute --mode keep`**（会写回冗余线），改用只读 `wishboard lceda measure` 取最终指标。自动布线或人工后处理留下的任意角斜线与碎段必须整理到 45° 整数倍网格，最终用 `layout-check` L6（方向）+ L7（转角）与目视复核。**整板重排/自动布线要用户本次明确授权**，原话记进运行记录；没授权时先增量补线（每轮 save→reload→DRC，只补 Connection Error 里的网）。
11. **规范与案例分开**：本 Skill 和 playbook 写通用规则；示范板的坐标、线宽、间距和脚本数据只在 `examples/usb_c_3v3_breakout/README.md` 作复现参考，不要当通用模板照抄。

## 需求提问（以效果为准）

- 影响电路正确、可制造、结构兼容、成本的未知项（A 类）**必须问清楚，不设题数上限**；不影响结果的不问。
- 尽量一次性给出**决策卡**：每题有选项、取舍说明、推荐项；用户回答后复查，只追问新暴露的 A 类项。
- 规格完备性、冲突清零、可行性定级都满足后才进入生成。

## 分阶段参考（进入相应阶段前读取，不要一次性全读）

- 原理图阶段 → `skill/references/schematic-playbook.md`（版面、按功能分块/按需多页、逐块画法、ERC 修复顺序、PNG 自检）
- 布局 / 布线 / DRC / 导出阶段 → `skill/references/pcb-playbook.md`（结构先行、DFA/SMT、线宽分级与上限、45° 走线几何、整板重排的引擎口径、平面完整性、DRC、导出与渲染图）
- 自动布线调用与衡量 → `skill/references/autoroute-spec.md`（参数语义、轮询/取消、指标、分级、重试与视觉自检）
- 阶段收尾 / 导出前 / 下单前 → `skill/references/checklists.md`（阶段清单 + 校验证据 `verification.json` 字段对照）
- 直接写 Source API 或排查 EDA 行为 → `skill/references/lceda-api-notes.md`（**先读其 §0 官方口径**；签名仍以 `doc api` 为准）
- 官方文档（冲突时以官方为准）→ `https://prodocs.easyeda.com/docs/cli-for-ai.md`（面向 AI 的 CLI 手册）、`https://prodocs.easyeda.com/en/api/guide/cli.html`（CLI 全量说明）、`doc api` / `doc format` 现查
- 官方 skill 仓库 → `https://github.com/easyeda/easyeda-cli-skill`（Apache-2.0；探测器、版本门槛、`doc` 渐进查询纪律、troubleshooting 表都以它为准，本项目用 `wishboard lceda detect` 复刻其探测器）
- 想看实测案例而不是规范 → `examples/usb_c_3v3_breakout/README.md`、`docs/reference-candis-s31.md`
- 想知道某条规范是凭什么定的 → `docs/pcb-routing-decisions-foc1503.md`（**决策记录，不是规范**；规范条文只在 references 里）

## 质量证据（让规范可判定）

- D3（ERC / PCB DRC / 网表比对）不要手填：画完/改完跑 `wishboard lceda evidence`（或 MCP `lceda.evidence`），驱动自动采集并写入 `verification.json`，同时落盘网表文件。
- 布局/布线/DFA 自动检查：摆好布局或改完走线后跑 `wishboard lceda layout-check`（离线读 `.epcb2`，写 `artifacts/layout_check.json`），核对 L1 外廓重叠、L2 邻件/返修间隙、L3 板框包住旋转外廓、L4 连接器贴边/USB-C 开口、L5 丝印越界/压焊盘/文字重叠、L6 布线角度（≥2mil 线段方向为 45° 整数倍，微段单列不计违规）、L7 转角（相邻两段 ≥89.5° 判直角/回勾 fail、>50° 判软折 warn）、L8 工艺下限（过孔外径 ≥17.7mil / 内径 ≥7.9mil、过孔不得大于所在焊盘、线宽 ≥3.5mil、丝印字高 ≥32mil）、L9 走线穿器件、L10 T 型分叉与 L11 同网并行冗余（warn 级观感项）；它不能替代 `pcb.png` 放大目视和真实 DRC。
- D1/D2/D4/D5 核对完成后，调用 `qa.record`（或 `wishboard qa record evidence.json`）记录**实际采集到的结果**；字段对照见 `skill/references/checklists.md`。
- 不虚构证据：没跑过的检查不填；证据只填实际读回的结果。
- 导出制造文件与渲染图：`wishboard lceda export`（或 MCP `lceda.export`）→ `artifacts/`（`gerber.zip`、`bom.csv`、`pick_and_place.csv`、`pcb_netlist.net`、`pcb_doc.pdf`、`pcb.png`、`schematic.png`、可选 `pcb_3d.step`、`bom_summary.json`），PNG 同步进 `screenshots/`。
- 导出前跑 `qa.verify`：Q1–Q6 + D1–D5 全部可判定，`order_ready` 为「是」才向用户声明可下单；D5 实板点亮在下单后补。

## 侧车工具（若已连接 wishboard MCP）

- 驾驶：`drive.start` · `drive.status` · `drive.narrate` · `drive.checkpoint` · `drive.rollback` · `drive.pause` · `drive.set_grade`
- EDA 托管驱动：`lceda.init` · `lceda.build` · `lceda.tree` · `lceda.evidence` · `lceda.export` · `lceda.autoroute` · `lceda.close`
- 质量与交付：`qa.verify` · `qa.record` · `qa.diff` · `qa.export`
- 知识库与规格：`kb.blocks` · `kb.rules` · `spec.card`

> CLI 对应：`wishboard lceda init|build|tree|evidence|export|autoroute|measure|layout-check|close`（`measure`、`layout-check` 为 CLI 专用只读工具）。