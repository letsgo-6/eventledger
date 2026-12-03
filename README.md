# EventLedger

EventLedger 是一个可自托管的投资事件情报 Agent。它把公告、资讯与市场传闻归并成事件档案，让研究员按时间线核对原文、证据等级，以及每次结论变化的原因。

[快速开始](#快速开始) · [架构与企业级改造](docs/architecture.md) · [测试与评测](#测试与评测) · [Apache-2.0](LICENSE)

- **核查原文** · 从结论定位到原文 Span，按 E1–E5 区分一手披露、二手资讯和传闻，合并转载时保留信源关系。
- **复盘变化** · 对照事件发生、披露、抓取和更新时间，查看版本差异、被推翻的主张和异动通知。
- **保留人工判断** · 支持合并、拆分、消歧和纠偏。流水线重跑时，人工锁定结果优先。
- **接入实时来源** · 在自己的实例中配置 DeepSeek 或兼容模型、iFinD MCP 与扶摇 API，检索公告和行情，经确认后建档。

## 演示

![EventLedger v2.4 工作台，显示对话输入、核心档案导航和推荐核验流程](docs/media/eventledger-demo.png)

截图来自 v2.4 原验收环境，显示 20 个精选档案。[公网演示](https://eventledger-web.onrender.com)提供 8 个原创虚构档案，覆盖传闻核验、版本对照、简称消歧、异动通知、行情缺失和人工纠偏。[演示设置](https://eventledger-web.onrender.com/settings)可体验配置流程，连通性反馈为模拟。

## 快速开始

安装 Docker 和 Docker Compose。在**新克隆**的仓库根目录执行以下命令。首次启动需联网拉取镜像及安装依赖，离线演示在本机完成数据恢复与规则计算。

```powershell
git clone https://github.com/letsgo-6/eventledger.git
cd eventledger
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
docker compose --profile full up -d
```

打开 [本地工作台](http://127.0.0.1:3000)，在「核心档案库」选择「循光微栈（虚构）」，从 v1 传闻切换到 v2 澄清，查看推翻的断言、原文和模拟行情。后端健康检查位于 [本地 FastAPI](http://127.0.0.1:8000/v1/health)。

公开版默认 `DEMO_MODE=true`，Compose 使用本地 PostgreSQL 和 [虚构样本](data/demo)，无需外部密钥。本机已有 `.env` 时会直接使用该配置。请为演示选用独立数据库。

### 接入自有接口

打开侧栏「系统设置」，填写自己的接口地址和密钥，关闭演示模式，再测试连通性。设置会影响当前服务实例。共享环境请限制配置写入权限，凭证通过部署平台的环境变量或密钥服务管理。 [部署与回滚](docs/deploy_and_rollback.md)

## 当前架构

Next.js 服务端通过读连接池查询 PostgreSQL 视图与读模型。写入、人工纠偏和 Agent SSE 经 Web API 代理转发至 FastAPI。FastAPI 将原文、主张、事件版本、通知和审计记录写入 PostgreSQL。公开版启动时通过规则流水线恢复虚构数据。

- [v2.4 实现架构图](docs/media/architecture-current.png)
- [企业级目标架构图](docs/media/architecture-enterprise.png)
- [实际代码路径、改造对照与迁移顺序](docs/architecture.md)

## 开发与测试

| 路径 | 内容 |
| --- | --- |
| [apps/web](apps/web) | Next.js 工作台、事件详情、通知、评测与配置界面 |
| [services/pipeline](services/pipeline) | FastAPI、实时 Agent、S0–S8 流水线与测试 |
| [packages/schema](packages/schema) | PostgreSQL 迁移和数据契约 |
| [data/demo](data/demo) | 原创虚构文档、模拟行情和精选事件清单 |

手动开发可通过 `pip install -e "./services/pipeline[dev]"` 安装后端依赖，在 `apps/web` 使用 `npm ci` 和 `npm run dev`。从宿主机访问容器数据库时，连接地址的主机名由 `db` 改为 `127.0.0.1`。 [手动运行与故障排查](docs/deploy_and_rollback.md)

## 测试与评测

先在专用 PostgreSQL 演示库恢复样本，再运行 `python -m pytest services/pipeline/tests -q`。公开版验收为 **42 项通过、1 项跳过**，跳过项依赖本地真实盲测集。验证覆盖证据 Span、版本演化、人工优先、故障降级、流式响应及设置脱敏。 [故障矩阵](docs/fault_matrix_report.md) · [AI 使用与验证记录](docs/AI_LOG.md)

原验收环境使用 30 个真实事件作冻结盲测，LLM 归并的 Pairwise F1 为 dev **0.9526**、test **0.9515**。这些是历史指标。公开版的虚构样本用于操作演示。

## 边界

- 跨期分笔、框架协议与正式合同、标题与正文冲突等情况仍需人工复核。仅有标题的文档按规则降级，市场回顾只基于历史行情。
- 当前版本支持小规模自托管。共享公网演示在 Web 和 FastAPI 都启用 `EVENTLEDGER_PUBLIC_DEMO=true`，只开放浏览与离线证据问答。多租户隔离、持久任务队列和集中密钥管理属于企业级改造方案。 [公网部署设置](docs/deploy_and_rollback.md#共享公网只读演示) · [企业级架构](docs/architecture.md)

## 授权

EventLedger 自有代码按 [Apache License 2.0](LICENSE) 授权。iFinD、扶摇及其他第三方数据、样本和衍生归档遵循各权利方的授权条款。公开仓库仅收录已确认可再分发的第三方资料，当前演示数据为原创虚构样本。
