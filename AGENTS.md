# AGENTS.md — 给在本仓库工作的 AI Agent

## 项目一句话

许愿板 WishBoard：让 AI 以托管模式驱动嘉立创 EDA 专业版（`lceda-pro` CLI / MCP）完成「一句话到可下单 PCB」的扩展套件，含施工 Skill、观测与 QA 侧车、驾驶舱面板。

## 常用命令

```bash
uv venv && uv pip install -e ".[dev]"   # 安装（核心零第三方依赖）
uv run pytest -q                        # 全部测试（无需真实 EDA，驱动测试用假 CLI）
uv run pytest tests/test_spec.py -q     # 单个测试文件
wishboard case validate --dir cases --replay
wishboard doctor                        # 环境自检
```

- 状态目录默认 `.wishboard/`（已 gitignore），用环境变量 `WISHBOARD_HOME` 覆盖。
- 驱动测试通过 `LCEDA_PRO_BIN` 指向假 CLI 脚本（`.py` 会用当前 Python 执行）。
- `wishboard --mcp stdio` 启动 MCP 侧车；`wishboard dashboard` 启动本地驾驶舱（仅 127.0.0.1）。

## 核心设计原则（不要违背）

1. **AI 亲自画板，工程权限全开**：不要给写入操作加审批闸门或白名单；安全靠检查点、旁路看门狗和 QA 校验，不靠限制权限。
2. **官方 CLI 是执行底座**：不要绕过 `lceda-pro` 自造 EDA 内核；不要在代码或提示词里硬编码 API 签名——运行时用 `lceda-pro doc api` / `doc format` 查询当前版本。
3. **写后等屏障**：批量写入后等待 `waitForAllDocsConsistent` / `waitForPersistReady`，`invoke` 返回 `ok:true` 不代表业务成功，必须检查 `value`（本仓库封装为 `Envelope.require_ok()`）。
4. **只动自己的会话**：CLI 打开的会话用完 `session close --session <id> --destroy`；绝不关闭用户自己打开的会话。
5. **唯一保留的人工动作是真实付款下单**，其余不要拦截。
6. **提问以效果为准**：影响电路正确、可制造、结构兼容、成本的未知项（`wishboard/spec.py` 的 A_FIELDS）必须问清楚，不设题数上限；不影响结果的不问；不虚构能力与结果。
7. **积木库只是参考工法与拓展方向**（`kb/registry.json`）：不要为了铺库而限制 AI 的自由度；新增积木要有来源、许可、验证等级和自检用例，未验证的保持 `unverified`。
8. **不虚构测试结果**：兼容性表、指标表、案例 transcript 只填实测数据。
9. **外部方案只学思路不拷代码**：只吸收可判定的判据与纪律，不引入第三方执行底座；无 LICENSE 的代码与文本一律不复制。

## 代码结构（需要跨文件理解的部分）

- `wishboard/lceda.py`：`lceda-pro` CLI 的 subprocess 封装（Windows 下不能用 PowerShell 直接捕获其 stdout）；所有命令返回 `Envelope`。
- `wishboard/runstore.py`：每次托管运行 = `.wishboard/runs/<run_id>/{state.json, events.jsonl, checkpoints/, artifacts/, screenshots/}`；MCP、CLI、驾驶舱共用同一套文件。
- `wishboard/checkpoint.py`：把工作区快照到 `checkpoints/NNN_label/workspace` + `manifest.json`（sha256 清单）；回滚时清理工作区（保留 `.git`）再还原并校验哈希。
- `wishboard/spec.py`：A 类字段与冲突规则的单一来源（`spec/A_FIELDS.md` 是摘要，改字段时同步）。
- `wishboard/mcp_server.py`：零依赖的换行分隔 JSON-RPC MCP stdio 服务器，工具在 `TOOLS` 中声明。
- `wishboard/dashboard.py`：`ThreadingHTTPServer` 内嵌单页驾驶舱，SSE 轮询 `events.jsonl`，POST 仅 `/api/pause` 与 `/api/rollback`。

## 提交与记录

- 保持真实、连续、小步的 commit 历史，不要临近截止一次性上传成品。
- README、演示视频话题、相关文档中保留统一话题：`#嘉立创EDA AI生态热身赛`。
- 生成物（Gerber/BOM/截图等）默认不入库，放 `exports/` 或 `runs/`（已在 `.gitignore`）。

## 语言与风格

- 文档以中文为主，术语保留英文原名（如 ERC、DRC、BoardSpec、MCP）。
- 测试案例必须可一键复现，优先提供无需 API Key 的 `--replay` 模式。