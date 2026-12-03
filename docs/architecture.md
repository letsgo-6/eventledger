# EventLedger 架构说明

[项目首页](../README.md) · [当前实现 PNG](media/architecture-current.png) · [企业级方案 PNG](media/architecture-enterprise.png)

## 01 · v2.4 当前实现

![EventLedger v2.4 当前实现：Next.js 读取 PostgreSQL，FastAPI 编排写入、实时 Agent 与离线流水线](media/architecture-current.png)

| 链路 | 当前实现 |
| --- | --- |
| **服务端读取** | Next.js SSR 通过 `pg` 连接池读取 `v_event_list`、`event_read_model` 与相关表，热点查询使用进程内 TTL 缓存。连接优先使用 `DATABASE_URL_READONLY`，缺省时使用 `DATABASE_URL`。 [读取连接池](../apps/web/lib/db.ts) · [查询层](../apps/web/lib/queries.ts) · [缓存](../apps/web/lib/cache.ts) |
| **交互与写入** | Next.js API 转发建档、人工修正、关注通知与 Agent 请求。FastAPI 对已配置管理令牌的入口检查令牌，业务变更由后端事务持久化。Agent 的步骤、回答与证据引用通过 SSE 返回。 [Web 代理](../apps/web/lib/pipelineProxy.ts) · [流式路由](../apps/web/app/api/agent/chat/stream/route.ts) · [FastAPI](../services/pipeline/app/main.py) |
| **实时来源** | 实时编排按用户意图区分聊天、库内研判、文本分析与外部检索。在线调用可接 DeepSeek 或 OpenAI 兼容模型，并取 iFinD 公告和资讯、扶摇行情。确认建档后再写入档案。 [编排](../services/pipeline/pipeline/realtime_ai.py) · [外部数据源](../services/pipeline/pipeline/live_sources.py) |
| **离线恢复** | Compose 启动时执行迁移与恢复。公开版从 `data/demo` 导入虚构文档和行情，依次执行归一、主张抽取、候选归并、冲突判定、版本演化、读模型构建和通知合并。 [恢复脚本](../services/pipeline/scripts/restore_demo_snapshot.py) · [流水线](../services/pipeline/pipeline/runner.py) |
| **证据与审计** | PostgreSQL 保存原文、主张、事件成员、版本、人工覆盖和审计流水。原文 Unicode Span、E1–E5 分级、金额口径及人工锁定支撑复核。模型或来源不可用时记录降级。 [表结构与视图](../packages/schema/migrations/001_init.sql) · [确定性规则](../services/pipeline/rules) |
| **配置** | Web 管理界面遮蔽敏感字段，在本地保存实例的 `.env` 配置，并通知后端重载。这里管理的是整个实例的设置，适用于可信的单实例使用场景。 [配置实现](../apps/web/lib/envSettings.ts) · [配置路由](../apps/web/app/api/settings/route.ts) |

## 02 · 企业级目标架构

![EventLedger 企业级目标架构：企业身份与 API 边界、租户读模型、事务 Outbox、持久队列与证据治理](media/architecture-enterprise.png)

目标使用方是共享一套服务的多机构投研团队。保留现有证据分级、版本状态机、人工优先与降级语义，优先补齐身份边界、可靠任务与数据治理。以下组件是改造方案。

| 改造点 | 当前做法 | 企业级替换与验收 |
| --- | --- | --- |
| **身份与授权** | 面向单实例的设置和可选后端管理令牌 | 企业 SSO/OIDC + 会话 + API 层租户与对象授权。角色区分研究员、复核员、管理员与审计员，合并、纠偏及导出可要求复核。数据库行级安全作为纵深防御，后台任务沿用同一租户上下文。以跨租户事件读取、SSE 订阅、缓存命中和后台任务验证隔离。 |
| **配置与外部访问** | 实例级 `.env`、进程配置和各调用点直接访问供应商 | 用托管密钥服务按机构及供应商管理、审计和轮换凭证。经统一出站层调用 LLM、MCP 与行情接口，按供应商及机构实施配额、超时和可观测降级。设置页保留配置状态和测试结果。 |
| **任务执行** | 启动恢复、同步 CLI 或请求内跑批。浏览器 SSE 负责交互 | 即时问答维持 SSE，采集、重建、评测和通知走持久队列与 Worker。业务事务内写 Outbox，由分发器投递。Worker 使用幂等键、有限重试、死信和可重放进度。断开页面或重启 Worker 后仍能查询同一任务。 |
| **查询与缓存** | Next.js 直连 PostgreSQL，使用进程内 TTL 缓存 | Next.js 经鉴权查询接口访问按租户构建的读模型，热点查询再接 Redis。缓存键含租户、权限范围和读模型版本。需要写后立即读的场景查主库或校验投影进度，读压力上升后引入只读副本。 |
| **事实与证据** | PostgreSQL 同库存放原文及派生对象，随交接包恢复离线样本 | PostgreSQL 保留权威状态、结构化主张与版本。原文归入有版本控制的对象存储，记录内容哈希、来源授权、留存策略和 Span 所引用的对象版本，按租户与数据分类控制导出。 |
| **审计与恢复** | 管线阶段记录、业务审计和基本健康接口 | 将请求、任务、外部调用和证据访问汇合到同一追踪标识。监测队列延迟、来源失败、投影滞后与费用额度。对数据库启用时间点恢复，演练恢复后从事件与 Outbox 重放投影和通知。 |

### 落地顺序

1. **公网与身份边界** · 先升级基础依赖，启用企业登录、按租户的数据授权和集中凭证管理。最先验收跨租户及越权访问。
2. **可恢复的任务与证据** · 让采集和档案重建进入持久队列，将证据版本与业务状态绑定。用 Worker 重启、重复投递和来源超时验证幂等、重试与降级。
3. **按实测负载扩容** · 当读延迟、队列滞后或数据库连接压力达到约定目标时，再引入共享缓存、只读副本和 Worker 自动扩缩。用恢复演练验证既定的恢复时间与数据恢复点。
