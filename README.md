# 事件档案 EventLedger — 投资事件情报 Agent 与证据时间线 (`v2.4`)

> 将公告、新闻、研报观点、互动易问答与市场传闻归并到可重建的事件档案，以确定性规则内核守住证据等级（`E1–E5`）与数字口径边界，以双模流式 AI Agent 提供对话式核验、实时调用 iFinD MCP / 扶摇外部 API 检索、手工/一键导入建档与原文 Span 溯源体验。

> GitHub 公开版默认离线，内置原创虚构文档、标的和模拟行情。真实 iFinD、扶摇快照、标注集与归档成果留在本地交接包，历史实测指标仅供了解项目基线。

---

## 1. 目标用户与核心产品回答

- **目标用户**：A 股行业研究员、卖方/买方投研助理与风控核查人员。
- **核心痛点**：同一投资事件常以市场传闻/自媒体片段率先扩散，随后触发公司澄清公告、进展公告、年报更正或媒体改写。传统资讯流将传闻与一手披露混排，极易混淆事实真伪、时间顺序与金额口径。
- **核心回答**：
  1. **最初来自哪里？** 追溯原始信源渠道、发布方与同簇传播首篇（转载合并计数、不升权）。
  2. **事实如何变化？** 跟踪事件在 `pending / corroborated / confirmed / corrected / denied / disputed` 间的版本跃迁与 Diff 对照。
  3. **存在哪些证据冲突？** 并列展示对立主张、不同金额口径（绝不误相加）与各自 `E1–E5` 证据等级。
  4. **当前状态与标的关系？** 结合扶摇行情展示事件披露窗口历史表现（明确标注历史复盘、不做收益预测），支持关注事件变更合并通知。

---

## 2. 核心设计、五个不变量与 AI 角色

### 2.1 五个架构不变量
1. **事件可重建**：`event` 与 `event_read_model` 由 `raw_docs + claims + merge_decisions + human_overrides` 确定性重算产出。
2. **无 span 不 claim**：所有 AI 抽取与问答引用均须校验 Unicode 码点起止位置与真实 `claim_id`，缺失或越界直接拦截审计。
3. **转载不升权**：证据等级 `E1–E5` 由渠道一手性与量化属性决定，媒体改写聚为同簇，不叠加独立信源数。
4. **人工优先**：人工合并、拆分、结论纠偏与实体消歧以只追加锁定记录参与重算，流水线重跑 100% 不被覆盖。
5. **降级可见**：上游超时、空结果、LLM 非法 JSON、数字校验或合规拦截均显式暴露 `degraded` 或错误态，禁止静默正常。

### 2.2 AI 角色与双模实时编排
- **确定性规则内核**：时间四维锚点归一化、E1–E5 分级、独立簇计数、极性护栏、金额口径隔离、投顾合规词表扫描（`check_compliance`）。
- **离线/实时流水线 AI 调用点**：`claim_extract`、`polarity_verify`、`merge_judge`、`conflict_confirm`、`summary`、`event_qa`、`agent_chat`（全部绑定严格 JSON Schema，写入 `llm_cache` 与只追加 `audit_log`）。
- **双模流式 Agent 工作台（`/`，`POST /v1/agent/chat/stream`）**：
  - **智能意图路由 (`classify_agent_intent`)**：通用闲聊与技术概念自动走 **Chat 模式**（直连 DeepSeek `stream=True`，保留多轮记忆）；涉及库内关注标的或事件档案问答进入 **Event Agent 模式**；询问库外上市公司（如贵州茅台、宁德时代、比亚迪等）或明确要求查最新公告与行情时切入 **Live Search 实时外部检索模式**。
  - **在线 iFinD MCP & 扶摇实时工具 (`live_sources.py` / `POST /v1/live/fetch`)**：流式推送步骤中并发调用 `hexin-ifind-ds-mcp`（`search_notice` + `search_news`）与同花顺扶摇日线行情接口，完成 Span 定位、证据定级与数字合规校验，支持「查看原文 →」与「一键导入档案库」（自动扩展库外实体并生成初始 `v1` 时间线）。
  - **真异步分步流式 + 观察 (`astream_agent_chat`)**：按阶段实时推送步骤状态与真实中间观察（`observation`），点击证据芯片可在右侧随视口粘滞抽屉直接核验原文 Span 高亮，并支持沙盒实时研判「确认并入时间线」或「作为新事件导入核心档案库」。

---

## 3. 数据使用与冷热分层设计

- **题材与标的**：AI 算力基础设施与光模块 / PCB 硬件链（20 家代表性 A 股上市公司）。
- **真实数据来源**：
  - **同花顺 iFinD MCP**：通过 `hexin-ifind-ds-mcp` 与 `kuaicha-enterprise-mcp` 采集公开披露公告、财经资讯与互动易问答，保留真实 URL、四维时间与 `is_excerpt` / `title_only` 边界标记。
  - **同花顺扶摇 API**：拉取 20 家标的前复权历史日线行情与财务基础快照，用于事件窗口历史复盘展示。
- **本地交接包历史实测的冷热分层**：
  - **全量离线实测归档包（`data/benchmark_archive/`）**：导出完整实库实测产出，含 **`401` 篇原始文档**、**`313` 个归并事件**、**`849` 条结构化主张**、**`326` 条版本演化**、**`53` 条通知**与 **`308` 条审计日志**（无密钥，统计清单见 [`data/benchmark_archive/MANIFEST.md`](data/benchmark_archive/MANIFEST.md)）。
  - **线上核心精选档案（`data/curated_events.json`）**：默认聚焦 **20 个高信号典型事件**（100% 覆盖全部多版本演化、争议事件、6 类状态与 E1–E5 层级），配合进程内 30 分钟只读缓存、启动并发预热与按前缀精准失效，实现核心页面与详情瞬开。

---

## 4. 页面地图与本地启动

| 路由 | 功能定位 | 核心亮点 |
|---|---|---|
| `/` | **Agent 对话工作台** | 自由 DeepSeek 流式对话 + 分步 `observation` + 在线 iFinD/扶摇工具检索 + 一键导入建档 + 右侧跟随 Span 抽屉 |
| `/events` | **核心档案库（20 精选 + 实时建档）** | 切面胶囊 + 0ms 客户端筛选 + **「+ 导入情报 / 建档」弹窗**（粘贴/上传 `.txt/.md`/实时查库外标的导入） |
| `/events/[id]` | **事件演化时间线** | 默认一行外露四维时间锚点（发生/披露/抓取/更新）+ 版本 Diff + 冲突对照 + 三轨时间线 + 侧边 AI 溯源助手 + 扶摇窗口卡 |
| `/notices` | **变更中心与异动通知** | 状态翻转/否认/更正/冲突追踪，24h 合并提醒与直达版本对比 |
| `/eval` | **AI 评测中心** | 30 事件黄金集（21 dev / 9 test）三档基线对比、混淆矩阵与 5 类真实失败剖析 |
| `/audit` | **审计与消歧中心** | 只追加 LLM 审计流水、Token/耗时统计、简称撞车（「曙光」）待确认队列、人工修正台账 |
| `/dev/states` | **异常与边界陈列室** | 11 类系统异常、降级与边界状态集中展示 |
| 侧栏左下角「系统设置」 | **`.env` 与 API 密钥管理中心** | 支持脱敏展示、修改/清除/一键清空 LLM/iFinD/扶摇/数据库 URL 与密钥，双端热重载与 4 项实时连通性探测 |

### 公开版离线启动

在新克隆的仓库根目录运行以下命令。首次安装依赖需要网络，演示数据与规则计算在本地完成。

```powershell
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
docker compose --profile full up -d
```

打开 `http://127.0.0.1:3000/events`，进入「循光微栈（虚构）」查看传闻到澄清的版本、证据原文和模拟行情。演示配置从 `data/demo/` 恢复到本机 PostgreSQL，默认 `DEMO_MODE=true`。Docker Compose 默认只在本机监听，复用已有数据库时请选择专用演示库。

在自己的实例中，可打开左下角「系统设置」，填入自有 DeepSeek、iFinD MCP、扶摇密钥与接口地址，关闭演示模式后接入实时服务。共享实例部署应由管理员控制可修改配置的入口。

### 本地手动运行

1. 复制 `.env.example` 为 `.env` 并配置 `DATABASE_URL` 等环境变量。从宿主机连接本机 Docker Postgres 时，应将数据库主机名从 `db` 改为 `127.0.0.1`。已有本地配置可直接复用。
2. 安装依赖并构建前端：
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip install -e "./services/pipeline[dev]"
   cd apps/web; npm ci; npm run build
   ```
3. 启动后端与前端（或使用 `docker compose --profile full up -d`）：
   ```powershell
   $env:PYTHONPATH = "$PWD\services\pipeline"
   .\.venv\Scripts\uvicorn app.main:app --app-dir services/pipeline --port 8000
   cd apps/web; npm run start
   ```
   访问 `http://127.0.0.1:3000/`（首次进入会自动并发预热核心 20 档案缓存）。

---

## 5. 评测结果、测试覆盖与实测性能

### 5.1 本地交接包的历史 30 事件盲测基线（`gold_b3_v1`）

| 划分 | 方法 | Precision | Recall | Pairwise F1 | 簇纯度 |
|---|---|---:|---:|---:|---:|
| `dev` (21 事件 / 169 篇) | `rule` | 0.9462 | 0.5658 | 0.7082 | 0.9586 |
| `dev` (21 事件 / 169 篇) | `embedding` (TF-IDF) | 0.5609 | 0.9899 | 0.7161 | 0.7988 |
| `dev` (21 事件 / 169 篇) | `llm` (`merge_judge v1.1`) | 0.9180 | 0.9899 | **0.9526** | 0.9408 |
| `test` (9 事件 / 60 篇) | `rule` | 0.8586 | 0.3744 | 0.5215 | 0.9667 |
| `test` (9 事件 / 60 篇) | `embedding` (TF-IDF) | 0.7457 | 0.5683 | 0.6450 | 0.9333 |
| `test` (9 事件 / 60 篇) | `llm` (`merge_judge v1.1`) | 1.0000 | 0.9075 | **0.9515** | 1.0000 |

- Span 有效率 **100.00%**、`claim_type` / 极性 / 时间归一准确率均为 **100.00%**（详单随本地交接包留存）。

### 5.2 自动化测试与安全审计
- 本地交接包历史执行 `pytest services/pipeline/tests -v`：**`32/32 passed`**（`74.93s`），覆盖：
  - 主链路（金额口径隔离、极性冲突翻转、10 家转载同簇不升权、24 小时通知合并）；
  - 14 类故障注入与降级（数据源超时、200 空响应、仅标题降档、旧闻重发、英文未处理、LLM 超时/非法 JSON、人工重跑保护等，见 [docs/fault_matrix_report.md](docs/fault_matrix_report.md)）；
  - `v2.1–v2.4` 新增链路：双模意图路由 + SSE 流式契约、在线 `iFinD MCP`/`扶摇` 检索降级与库外标的 `force_new_event` 建档、`.env` 热重载隔离与全站 `.tsx`/全库投顾禁词合规扫描（0 违规）。

---

## 6. 已知边界与未做事项

1. **5 类真实失败归因边界**：跨期分笔披露（`split_disclosure`）、子公司间接履约（`indirect_subsidiary`）、跨年报重复提及（`cross_annual_report`）、框架与正式合同措辞重叠（`framework_vs_formal`）、标题党与正文矛盾（`clickbait_mismatch`），本地交接包保存对应真样本与归档报告。
2. **输入边界处理**：英文/海外文档显式标记「未处理（不参与等级计算）」；仅标题缺正文文档自动降一档；简称撞车（如「曙光」）阻止默认并表并进入 `/audit#disambiguation` 待确认。
3. **未做事项**：邮件/Webhook 外发推送受 `NEXT_PUBLIC_ENABLE_WEBHOOK_NOTIFY=false` Feature Flag 控制默认关闭；全量多标的增量定时采集调度留待后续实现；90–120 秒录屏脚本见 [docs/demo_script_v1.md](docs/demo_script_v1.md)。

---

## 7. 授权

EventLedger 的自有代码按 [Apache License 2.0](LICENSE) 授权。iFinD、扶摇及其他第三方数据、样本与衍生归档遵循各权利方的授权条款。公开仓库仅收录已确认可以再分发的第三方资料。
