# AI 使用与验证记录（AI_LOG）

> 本文件按施工批次持续记录开发过程中使用 AI 辅助与系统内置 LLM 能力的真实观察、踩坑、修正与验证证据。

---

## Batch 1（环境、数据源探活与材料冻结）

### 1. 数据源接入与真实踩坑记录

| 编号 | 发现现象 | 根因定位 | 对策与工程落地 | 验证结果 |
|---|---|---|---|---|
| 1 | `iFinD MCP` 客户端配置文件缺失，且直接传入 PowerShell 单行 JSON 参数被吃掉引号导致 `JSONDecodeError` | 命令行 shell 转义破坏 JSON 结构；同时配置需严格隔离密钥 | 将官方配置脱敏保存至 `docs/ifind-mcp-config.json`（使用 `${IFIND_MCP_KEY}` 占位符），在 `probe_ifind.py` 中使用 Python 模块直调并做密钥零泄露扫描 | 全仓库扫描明文密钥命中 **0** 次 |
| 2 | `hexin-ifind-ds-mcp` 的 `search_notice` 返回长公告时末尾出现 `......以上仅为正文内容节选` | 官方为保护 LLM 上下文和 token 成本仅返回强相关片段，而非稳定完整全文 | 冻结模型显式增加 `is_excerpt` 标记；同时接入 `kuaicha-enterprise-mcp` 的 `basic_get_search_notice` 获取交易所官方 PDF 原文链接与精确 `declareDate` | 实测短公告完整、长公告显式标记截断，避免 Span 校验静默失败 |
| 3 | `hexin-ifind-ds-mcp` 的 `get_security_sections` 查询“互动问答”在试用账号下返回“未获取到符合查询条件的有效数据” | 试用权益限制或专题节点时间条件匹配偏窄 | 改用 `search_news` 检索“深圳证券交易所互动易/投资者提问/回复”同步文本，并在 `raw_docs` 中以 `ifind_qa` 渠道标记真实来源 URL | 成功稳定抓取互动易真实问答正文 |
| 4 | 实测部分资讯站返回历史异常 URL 日期片段（如 `19700122`）及媒体对同一公告的标题党改写 | 二手财经网站聚合归档或为博眼球放大涨幅/传闻 | 在 `manifest` 12 槽位中显式纳入 Slot 5（旧闻/异常时间戳）与 Slot 6（标题党），后续 S1/S5 按 `disclose_time` 与正文事实校验处理 | 已在真实冻结语料中命中验证 |
| 5 | `mask_database_url` 在用户误填含 `[密码]` 的 URI 时抛出 `ValueError` 并有在堆栈中泄露风险 | `urllib.parse.urlsplit` 把方括号误判为 IPv6 host | 捕获 `ValueError` 返回 `<invalid-database-url>` 并补充单测回归 | `test_config.py` 6/6 全绿 |

### 2. Batch 1-B 真实模型调用、排障与优化记录

| 编号 | 发现现象 | 根因定位 | 对策与工程落地 | 验证结果 |
|---|---|---|---|---|
| 6 | 初版 `claim_extract_v1.json` 调用 DeepSeek 46 篇核心文档全部触发 `LLM_INVALID_OUTPUT` 并降级 | v1.0 `system_prompt` 未展示具体 JSON 键名示例，模型自发输出了 `claim_text` 字段，未包含 Schema 要求的 `subject / action_code / object_text / confidence` | 将提示词升版为 `v1.1`，在 `system_prompt` 内嵌完整 8 字段 JSON 示例与枚举列表；系统在失败时也严格按不变量 #5 标出 `degraded` 而非静默忽略 | 重跑后 46/46 篇全部成功（0 降级），总消耗 `37,340` input tokens / `19,518` output tokens |
| 7 | `deepseek-chat` 在 46 篇抽取中返回 1 条改写/拼接型引文 | 大模型偶尔微调原文标点或拼接句子导致与原文不完全一致 | 规则内核 `rules/span.py` 强制按 Unicode 码点匹配，未精确命中原文则整条丢弃并写入 `audit_log(action='span_rejected')` | 入库 **849/849 条** claim 100% 精确命中原文切片，`span_rejected=1` 可审计 |
| 8 | 远程连接 Supabase Postgres 时 `S0/S1` 循环单条 SQL 耗时 >3 分钟 | 401 篇 `raw_docs` 逐条往返执行 `UPDATE` 触发 400+ 次网络 RTT | 改用 `jsonb_to_recordset` 单句批量更新与 SQLAlchemy 批量列表写入，并将 `market_snapshots` 预加载入内存切片 | 全量 `--scope all`（401 篇文档 + 5,614 条行情 + 173 个事件读模型）总耗时降至 1 分钟内 |
| 9 | React SSR 渲染 `<span>数据未获取：{sourceName}</span>` 时在文本插值间输出 `<!-- -->` 注释 | Next.js 15 SSR 边界机制 | 浏览器 DOM 文本正常无影响；自动化 HTML 源码校验脚本先清理 HTML 注释后再做文本断言 | E2E 对 `/`、`/events/[id]`、`/dev/states`、`/v1/health`、`/api/health` 全部 200 通过 |

### 3. Batch 2 事件智能、评测对比与真实降级记录

| 编号 | 发现现象 | 根因定位 | 对策与工程落地 | 验证结果 |
|---|---|---|---|---|
| 10 | `embedding` 基线在 `dev` 集上 `Precision=0.7309`（低于 `rule` 的 `1.0`） | 同一公司（如行云科技）多桩独立事件均高频出现“算力”“合同”词根，仅靠向量余弦会误合并不同事件 | 引入 `merge_judge_v1` 提示词让 LLM 显式区分同主体下的独立事件并输出 `differing_aspects` | `dev` F1 从 `0.8246` 提升至 **`0.9626`**，`test` F1 从 `0.6795` 提升至 **`0.8896`** |
| 11 | S7 对 25 个核心事件执行 `summary` 合成时，有 2 个事件触发 `LLM_INVALID_OUTPUT` | 模型生成结果未通过严格 JSON Schema 校验 | 严守不变量 #5，自动回退确定性规则摘要并对这 2 个事件标 `degraded=true`，前端顶部显式展示降级横幅 | 其余 23 个事件全部通过 `verify_summary_numbers` 与 `check_compliance`，0 静默正常 |
| 12 | `S5` 冲突检测中，若对传闻 vs 官方澄清全保留 `open`，会导致所有澄清事件卡死在 `disputed` | 状态机 `disputed` 优先级高于 `denied` | 在 `conflict_confirm` 明确给出高可信官方 E1/E2 采信侧时将冲突置 `resolved` 并记录裁决理由，保留同等级无定论冲突为 `open` | 产出 2 个 `open`（金额不一致待核实）+ 3 个 `resolved`（澄清/框架口径冲突） |

### 4. Batch 3 全量评测回归、人工闭环与只追加审计修复

| 编号 | 发现现象 | 根因定位 | 对策与工程落地 | 验证结果 |
|---|---|---|---|---|
| 13 | 初次运行 30 事件全量评测（`gold_b3_v1`，`merge_judge v1.0`）时，`test` 集 `llm` F1 仅 `0.7958`（`Precision=1.0`, `Recall=0.6608`, 预测 24 簇 vs Gold 9 簇），低于 `0.80` 门禁 | ① 同标的多份重名年报/半年报占满 `top-4` 候选槽位导致其余同事件文档孤立；② `v1.0` 提示词对分阶段募投调整/保荐核查/同期异动核查等子流程未明确界定合并口径 | 严守不改 gold 标签准则：① `run_eval.py` 先对同标的重名标题建代表节点并扩增至 `top-6` + 时间邻接链；② 基于 `dev` 集观察将 `merge_judge` 升版为 `v1.1`，自动失效旧缓存回归测试 | `test` 集 `llm` F1 从 `0.7958` 跃升至 **`0.9515`**（`dev` 从 `0.9366` 升至 **`0.9526`**），严格胜出规则与向量基线 |
| 14 | 需实现“被人工覆盖的 AI 审计记录可回链”，但数据库 `audit_log` 存在 `prevent_audit_log_mutation` 触发器禁止 `UPDATE` | `audit_log` 遵循 append-only 安全边界（§10.3），不可原地改写历史 AI 记录的 `overridden_by` | `human_ops.py` 写入新审计行时在 `INSERT` 阶段填入 `overridden_by=override_id`；P4 `/audit` 查询通过 `human_overrides` 目标匹配动态展示“已人工覆盖”链接与事件直达 | `pytest` 实库事务回归与 `/audit` 流水表 100% 关联，触发器零冲突 |
| 15 | S6/S7 全量重跑时不仅需保护 `event` 级 `one_liner`/`state`，还要保留 `actor='human:...'` 历史版本与 `claim` 级修正 | 原 `s6_versions` 执行 `DELETE FROM event_versions` 会抹掉人工操作产生的版本，且未回读 `claim` 级 `human_overrides` | 升级 `s4_merge`（同簇人工锚点合并保护）、`s6_versions`（顺延保留非 `pipeline` 人工版本 + 先注入 `claim` 级覆盖）、`s7_summary`（锁定 `one_liner` 不再调用 LLM 覆写并记录 `skipped_due_to_human`） | `test_reason_codes_and_live_db_rerun_protection_rollback` 验证 100% 保留人工结果且落审计 |

### 5. Batch 4 鲁棒性、离线快照、性能优化与合规审计

| 编号 | 发现现象 | 根因定位 | 对策与工程落地 | 验证结果 |
|---|---|---|---|---|
| 16 | Docker Compose 在中文工作目录名下未显式声明工程名会报错 `project name must not be empty` | Compose 默认按目录名过滤非 ASCII 字符生成项目名 | 在 `docker-compose.yml` 顶部显式配置 `name: eventledger`，并同步对齐 `web` 服务启动命令为 `npm ci && npm run build && npm run start` | `docker compose config -q` 0 错误通过 |
| 17 | 全库 S6/S7 重建 `event_versions`（326 行）与 `event_read_model`（313 行）在远程 Postgres 上单行 `executemany` 往返耗时偏长 | psycopg3 对多行大 JSON 插入产生数百次 WAN RTT | 将 `s6_versions` 与 `s7_summary` 写入均改造成单句 `jsonb_to_recordset` 批量写入 | 全量 `summarize`（313 读模型 + 25 重点事件结论）在 `30.22 s` 内完成 |
| 18 | 离线演示需求要求无外网 Key 可完整运行且缺失缓存时不得静默正常 | 默认配置强校验外部 Key 且普通调用缺缓存会发外网请求 | 新增 `DEMO_MODE=true` 配置加载与 `CACHE_MISS -> LLM_OFFLINE_CACHE_MISS` 显式降级，同时导出 `data/fixtures/llm_cache_snapshot.json`（1,385 条结构化输出，0 密钥） | `test_b4_faults_and_compliance.py` 14 条异常与 `DEMO_MODE` 单测全绿（`27/27 passed`） |
| 19 | v1.0 体验过于静态且页面/筛选切换耗时约 1-2s，同时缺少前端实时 AI 推理交互 | 仅离线跑批执行 AI 流程、每次 SSR 直连远端库且筛选依赖整页刷新 | 升级 `v1.1`：(1) 新增 `/v1/ai/analyze` 与 `/v1/events/{id}/ask` 及 `event_qa_v1` 提示词；(2) 新增前端 `LiveIntelAnalyzer` 实时抽取/语义归并/一键入库、`EventAiAssistant` 侧边栏强绑定 `claim_id` 溯源问答及 `aiMergeReasons` 推理卡片；(3) 新增进程内 `cachedQuery` TTL 缓存、写操作失效联动、`EventStreamWorkspace` 0ms 客户端筛选及产品化导航 | `28/28 pytest` 全绿、`tsc`/`next build` 零错，热切换 `/notices` `12.7-37.3ms`、`/eval` `11.1-32.3ms`、`/events/...` `43.3-59.2ms`，实时 `analyze`/`ask` 过 Span 与合规防线 |
| 20 | v1.1 全库 313 事件同时渲染仍带来 DOM 卡顿，界面文案偏工程/繁杂且缺少现代 Agent 对话工作台入口 | 首页仍以筛选表格为主，事件详情页一次性平铺全量时间网格与表单，全库与高价值核心事件未做冷热分层 | 升级 `v2.0`：(1) 导出 `data/benchmark_archive/` 全量无密钥离线包（401 文档/313 事件/849 断言/308 审计）并将线上默认收敛为 20 个高信号精选事件（`data/curated_events.json`）；(2) 后端新增 `/v1/agent/chat` 与 `agent_chat_v1.json`，前端重做极简左侧栏 `AppShell` + 居中对话首页 `AgentChatWorkspace`（含项目作用域、4 条预置工作流与右侧免跳页 Span 抽屉）；(3) 精准缓存前缀失效、详情页按需折叠四维时间/纠偏/前 8 主张懒展开，全站切换暖白极简 UX | `29/29 pytest` 全绿、`tsc`/`next build` 零错、`SECRET_HITS=0`；实测 `/` `15.7-37.8ms`、`/eval` `17.1-42.5ms`、`/events/evt_002281_sz_rumor_clarify_01?v=2` `23.0-44.0ms`、`/events` `42.1-89.1ms`；4 条 Agent 工作流全通 |
| 21 | 工作台仅能查库内事件，无法开展通用 DeepSeek 对话，且响应期间缺少思考与执行步骤反馈 | 缺乏意图分流与多轮历史上下文，后端同步阻塞返回全量 JSON 导致前端需等待 3-10s | 升级 `v2.1`：(1) 新增 `classify_agent_intent` 双模路由器与 `stream_agent_chat` SSE 生成器及 `POST /v1/agent/chat/stream`（普通话题直连 DeepSeek `stream=True` + 10 轮记忆；标的/传闻/公告触发事件 Agent 分步流式推进）；(2) 新增 Next.js 零缓冲 SSE 代理 `/api/agent/chat/stream`；(3) 升级 `AgentChatWorkspace` 支持 4 档模式切换、多轮上下文及截图同款实时步骤进度卡片与流式打字机渲染 | `30/30 pytest` 全绿、`tsc`/`next build` 零错、`SECRET_HITS=0`；端到端实测自由对话 84 个流式分片过合规，事件 Agent 首帧 `31.2ms` 实时推进 8 个步骤事件并绑定 5 条 Span 引用 |
| 22 | 界面风格割裂、缓存仅覆盖部分档案、步骤流与按钮不够显性，且四维时间隐蔽并遗留杂项文件 | 暖米色风格跨页不统一；缓存仅预热前 6 个档案；四维时间折叠于抽屉内；遗留 `-p` 空目录且文档滞后于 v2.2 | 升级 `v2.2`：(1) 全站（`/`、`/events`、`/events/[id]`、`/notices`、`/eval`、`/audit`）统一为纯白极简 + `#F9F9F8` 侧栏 + 原创 `BrandLogo` 与高显性蓝/深灰按钮，右侧 Span 抽屉 `sticky` 跟随；(2) `/api/health?wait=1` 全量预热 20 个核心事件；(3) `astream_agent_chat` 实现 `s1`–`s4` 真异步阶段 `observation` 与流式输出；(4) 详情页默认外露一行四维时间条（发生/披露/抓取/更新）与显性 `定位原文`、`纠偏 / 拆分`、`人工核验与纠偏工作台` 按钮；(5) 删除 `-p` 目录并更新 `README.md` 与 `docs/demo_script_v1.md` | `30/30 pytest` 全绿（56.98s）、`tsc`/`next build` 零错、`SECRET_HITS=0`；预热后 `/` 7.2ms、`/events` 44.2ms、`/notices` 32.0ms、`/eval` 51.7ms、`/audit` 26.6ms、6 条精选事件 `10.2ms–33.0ms`；`QA STREAM`（157 deltas）与 `ANALYZE STREAM` 均实时推进 `s1`–`s4` |
| 23 | 需要支持任意事件手动/上传导入档案库，并支持 Agent 实时调用 iFinD MCP 与扶摇接口查库外公司最新资讯 | 此前导入只暴露局部并入按钮且库外公司会缺失实体；Agent 仅查库内 20 核心档案，未将已鉴权的 iFinD MCP 与扶摇日线封装为实时工具 | 升级 `v2.3`（方案 B）：(1) 新增 `pipeline/live_sources.py` 封装并发 `hexin-ifind-ds-mcp`（`search_notice`+`search_news`）与扶摇行情 API，支持任意 A 股代码/公司解析与 `fetch_status_log` 降级审计；(2) 扩展 `analyze_live_intel` 支持 `force_new_event`、`company_name`/`url`/`disclose_time` 透传、库外实体自动扩展与初始 `v1` 版本写入；(3) 新增 `/v1/live/fetch` 与 `/api/live/fetch`，`/api/ai/analyze` 改按前缀精准失效保留预热缓存；(4) 新建 `ImportEventModal.tsx` 接入 `/events` 顶部「+ 导入情报 / 建档」弹窗（贴文/上传/实时拉取一键建档）；(5) `AgentChatWorkspace.tsx` 新增「实时查资讯 (iFinD)」档位、扶摇行情条、原文「查看原文 →」与「一键导入档案库」/「作为新事件导入核心档案库」 | `31/31 pytest` 全绿（68.61s）、`tsc`/`next build` 零错、`SECRET_HITS=0`；端到端实测 `POST /api/live/fetch`（贵州茅台 `notice=3, news=4, close=1482.41`），`SSE LIVE_SEARCH` 实测 `227 deltas`、`6 live_items` 过合规；真实写入 `evt_live_d1315f84` 后验证 `/events` 与 `/events/evt_live_d1315f84` HTTP 200 并清理恢复纯净档案 |
| 24 | 需要在网页左侧栏提供可视化的 `.env`、API 密钥与接口 URL 配置入口，方便评委接入自有凭证体验 | 配置此前需手改根目录 `.env` 并手动重启双端进程；Next.js 与 FastAPI 均存在部分模块级启动时固化变量与硬编码外网基础 URL | 升级 `v2.4`：(1) `config.py` 新增 `fuyao_base_url`/`ifind_mcp_url` 动态支持与 `reload_runtime_env`，`db.py` 新增 `reset_engine`，`main.py` 新增 `POST /v1/settings/reload` 与 `POST /v1/settings/test`；(2) 新建 `apps/web/lib/envSettings.ts`（15 个白名单字段管理、密钥零明文回显、`process.env` + `.env` 同步）与 `/api/settings`（`GET/PUT/DELETE`）+ `/api/settings/test`，并升级 `db.ts`/`pipelineProxy.ts`/`chat/stream/route.ts` 动态取用；(3) 新建 `SettingsModal.tsx` 接入 `AppShell.tsx` 侧栏最下方「系统设置」按钮（支持单项清除、恢复默认、清空全部密钥、保存热重载及 4 项实时连通探测） | `32/32 pytest` 全绿（74.93s）、`tsc`/`next build` 零错、`SECRET_HITS=0`；实测 `GET /api/settings` 15 项字段零明文泄漏、`PUT` 无害往返持久化且 `pipelineReloaded=True`、`POST /api/settings/test` 实测 `db`/`llm`/`ifind`/`fuyao` 4 项全通（`ok`） |

### 6. AI 辅助开发边界守则

- 所有架构不变量（可重建、无 span 不 claim、转载不升权、人工优先、降级可见）均在代码与测试中做硬断言。
- 任何真实事件文本与行情数据均来自扶摇 API 与 iFinD MCP 实时拉取冻结，严禁让 AI 编造历史公告或数值。
