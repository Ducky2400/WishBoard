---
name: wishboard-lceda
description: >-
  以托管模式驱动嘉立创 EDA 专业版（lceda-pro）完成「一句话到可下单 PCB」的硬件设计：
  AI 全权操作工程，WishBoard 侧车提供检查点、看门狗、QA 与旁观面板。
  当用户想用一句话或需求做一块 PCB、修改已有工程、导出制造文件或在下单前做检查时触发。
---

# WishBoard · 嘉立创 EDA 托管施工 Skill

## 环境

- 嘉立创 EDA 专业版桌面客户端 **v4.1.118+**，半离线 / 离线模式，本地 `.eprj3` 文件夹工程。
- 开始前先确认：`lceda-pro doctor`、`lceda-pro mode query`、`lceda-pro --help`。
- 命令签名与设计文件字段一律用 `lceda-pro doc api` / `lceda-pro doc format` 查询当前版本，不凭记忆写。

## 施工原则

1. **你拥有工程全部权限**：直接动手画原理图、摆器件、布线、修 DRC、导出，不需要中间批准。
2. **每个里程碑留档**：完成规格确认、原理图、ERC、布局、布线、DRC、导出时，调用侧车 `drive.checkpoint` 打快照，并用 `drive.narrate` 推送当前进度与截图。
3. **写入纪律**：
   - 优先用 `SCH_Source*` / `PCB_Source*` 批量写入；单次 `invoke` 分批 20–25 个器件，大段代码用 `--code-file`。
   - 写后等屏障：读网表 / DRC 前 `waitForAllDocsConsistent`，读磁盘前 `waitForPersistReady`。
   - `invoke` 的 `ok:true` 只代表 JS 跑完，必须检查 `value` 里的业务结果。
   - 引脚坐标用 `getAllPinsByPrimitiveId()` 读回，不自行推算。
4. **失败处理**：读错误原文 → 归类 → 小步修复重试；连续修不好就回退到最近检查点、换策略或请用户接管，不连环盲改。
5. **会话卫生**：只操作自己打开的会话；结束时 `session close --session <id> --destroy`；不要关闭用户自己的会话。
6. **人工边界**：只有真正付款下单需要用户亲自确认；工程操作全部直接执行。
7. **诚实边界**：遇到不可行（电流、面积、热、超纲）要明说并给替代方案；不虚构结果，不在未校验时声称「可下单」。
8. **交付物**：ERC/DRC 结果、网表校验、BOM 与成本、Gerber/BOM/坐标文件/3D/渲染图、QA 报告、下单清单。

## 需求提问（以效果为准）

- 影响电路正确、可制造、结构兼容、成本的未知项（A 类）**必须问清楚，不设题数上限**；不影响结果的不问。
- 尽量一次性给出**决策卡**：每题有选项、取舍说明、推荐项；用户回答后复查，只追问新暴露的 A 类项。
- 规格完备性、冲突清零、可行性定级都满足后才进入生成。

## 分阶段参考（进入相应阶段前读取，不要一次性全读）

- 原理图阶段 → `skill/references/schematic-playbook.md`（版面、逐块画法、ERC 修复顺序）
- 布局 / 布线 / DRC / 导出阶段 → `skill/references/pcb-playbook.md`（结构先行、线宽分级、自动布线审查、DRC 修复顺序）
- 阶段收尾 / 导出前 / 下单前 → `skill/references/checklists.md`（阶段清单 + 校验证据 `verification.json` 字段对照）

## 质量证据（让规范可判定）

- ERC、DRC、网表比对、板级核对、BOM 核对完成后，调用侧车 `qa.record`（或 `wishboard qa record evidence.json`）把**实际采集到的结果**写入证据；字段见 `skill/references/checklists.md`。
- 不虚构证据：没跑过的检查不填；证据只填实际读回的结果。
- 导出前跑 `qa.verify`：Q1–Q6 + D1–D5 全部可判定，`order_ready` 为「是」才向用户声明可下单；D5 实板点亮在下单后补。

## 侧车工具（若已连接 wishboard MCP）

`drive.checkpoint` · `drive.rollback` · `drive.narrate` · `drive.status` · `drive.pause` · `drive.set_grade` · `qa.verify` · `qa.record` · `qa.diff` · `qa.export` · `kb.blocks` · `kb.rules` · `spec.card`