# EventLedger 部署、离线演示与回滚指南

## 一、无外部密钥离线一键启动（本地演示模式）

> GitHub 公开版以 `DEMO_MODE=true` 启动，用 `data/demo/` 的原创虚构样本和规则恢复档案。已有本地交接包时，仍可使用本地冻结样本和离线缓存。

### 方式 A：Docker Compose 一键启动全栈

```powershell
# 1. 在新克隆的仓库中创建演示配置
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
docker compose --profile full up -d

# 2. 查看服务健康检查状态
docker compose --profile full ps
```

### 方式 B：本地 venv + 云端/本地 Postgres

从宿主机连接 Docker Postgres 时，将配置中的数据库主机名由 `db` 改为 `127.0.0.1`。

```powershell
$env:PYTHONPATH = "$PWD\services\pipeline"
$env:DEMO_MODE = "true"
.\.venv\Scripts\python.exe -m scripts.restore_demo_snapshot
.\.venv\Scripts\uvicorn app.main:app --app-dir services/pipeline --port 8000
cd apps/web; npm run start
```

---

## 二、线上部署方案

1. **云托管架构（推荐）**：
   - `apps/web`：部署至 Vercel（配置环境变量 `DATABASE_URL_READONLY`、`PIPELINE_BASE_URL`、`PIPELINE_API_TOKEN`）。
   - PostgreSQL + pgvector：部署至 Supabase（通过 `packages/schema/migrations/*.sql` 按编号顺序只增不删迁移）。
   - `services/pipeline`：部署至 Railway / Fly.io（Docker 启动 `uvicorn app.main:app --host 0.0.0.0 --port 8000`）。
2. **国内访问兜底方案**：
   - 单台云主机运行 `docker compose --profile full up -d`，由 Nginx/Caddy 反向代理 `3000` 与健康检查端点。

---

### 共享公网只读演示

- 公开演示使用专用 PostgreSQL 演示库，先恢复 `data/demo/`，并为前端配置独立只读连接。
- 在 **Next.js 和 FastAPI 两个服务**都设置 `EVENTLEDGER_PUBLIC_DEMO=true`。前端在构建和运行时使用同一配置。后端设置 `DEMO_MODE=true`，外部密钥留空。
- 公开访客可以浏览证据、版本和通知，执行基于档案的规则问答。「系统设置（演示）」在页面内使用示例值模拟配置和连通性反馈，刷新后恢复默认值。真实配置、建档、纠偏、关注、通知标记、外部数据调用和跑批 HTTP 接口仅在自用模式提供。
- 公开演示恢复 8 个虚构档案和预置纠偏记录。重复恢复时，同一事件复用最新异动通知。评测页逐案对比预期状态与实际离线规则结果，人工纠偏案例保留原始失败结果。
- 可在两个服务配置同一 `PIPELINE_API_TOKEN`，供站点服务端访问后端的问答接口。保持该令牌在服务端。
- 发布前分别从前端和后端网址验证健康检查与规则问答，并确认管理请求返回 HTTP 403。配置修改通过部署平台进行。

## 三、健康检查与回滚策略

- **健康检查**：
  - Pipeline：`GET /v1/health`（检查 DB 表数量、`latest_run` 状态与近 5 条 `fetch_status_log` 异常）。
  - Web：`GET /api/health`（检查 Postgres 只读连接可用性）。
- **版本回滚**：
  - Git 保留全批次里程碑标签：`v0.1`（MVP-1 地基）→ `v0.2`（MVP-2 事件智能）→ `v0.3`（进阶 A 评测闭环）→ `v1.0`（终版交付）。
  - 数据库迁移遵循只增不删原则（`001_init.sql` 起步），代码可随时 `git checkout <tag>` 回滚而不破坏存量表结构。
