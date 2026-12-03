# EventLedger（`v2.4`）最小最新可运行交接包说明

> **交接定位**：本目录 `EventLedger-v2.4-handover/` 为剔除早期迭代文档、编译缓存与大体积冗余文本后的**最小最新可运行完整版**，保留当前可直接运行的 `.env` 密钥与环境接口配置，可直接用于本地启动、云端部署（Vercel + Render/Railway）与评委/面试官演示。

> 本文记录原本地交接包。GitHub 公开版及虚构样本的使用方式见 [README.md](README.md)。

---

## 一、最小可运行清单与剔除产物说明

### 1. 本交接包保留内容
- **前端工程（`apps/web/`）**：Next.js 15 + React 19 + Tailwind CSS 只读 SSR 与交互前端源码（不含 `node_modules/` 与 `.next/`）。
- **后端与 AI 引擎（`services/pipeline/`）**：FastAPI 唯一写入端、`S0–S8` 流水线、规则内核（`rules/`）、LLM/实时编排（`llm/`、`prompts/`、`pipeline/realtime_ai.py`、`pipeline/live_sources.py`）、32 项自动化测试（`tests/`）及配置热重载模块（`app/config.py`、`app/db.py`）。
- **数据库与契约（`packages/schema/`）**：PostgreSQL + pgvector 初始化迁移 `001_init.sql` 与校验 Schema。
- **数据与评测资产（`data/`）**：
  - `data/curated_events.json`：线上精选 20 个高信号典型事件清单；
  - `data/fixtures/` & `data/gold/`：401 篇脱敏原始材料、行情快照、LLM 离线缓存（1,385 条）及 30 事件黄金盲测集；
  - `data/benchmark_archive/`：全库离线归档包（401 文档 / 313 事件 / 849 主张 / 326 版本 / 53 通知 / 308 审计）。
- **核心交付文档（`docs/` + 根目录）**：
  - `README.md`、`HANDOVER_V2.4.md`、`DEPLOY_AND_NEXT_STEPS.txt`、`候选人附件_投资事件情报与证据时间线.md`
  - `docs/ifind-mcp-config.json`（iFinD MCP 服务地址配置）
  - `docs/AI_LOG.md`（全周期 24 条 AI 辅助开发与验证实录）
  - `docs/eval_b3_report.md`、`docs/gold_b3_review.md`（30 事件盲测基线与 5 类失败边界分析）
  - `docs/fault_matrix_report.md`（14 类异常与故障注入验收矩阵）
  - `docs/demo_script_v1.md`（120 秒演示分镜脚本文案）
  - `docs/deploy_and_rollback.md`、`docs/pre_submit_checklist.md`
- **运行配置（`.env` / `.env.example` / `docker-compose.yml`）**：完整保留当前可用的 Supabase PostgreSQL、DeepSeek、iFinD MCP 与同花顺扶摇 API 凭证（仅存于本地 `.env`，`.gitignore` 已严格拦截推库）。

### 2. 已剔除的旧版/中间产物
- 构建与缓存产物：`node_modules/`、`.next/`、`__pycache__/`、`.pytest_cache/`、`*.egg-info/`、`.venv/`、`.git/`、`tsconfig.tsbuildinfo`
- 早期施工中间文档：`EventLedger_开发架构与施工批次_v1.md`、`docs/demo_b1.md`、`docs/demo_b2.md`、`docs/demo_b3.md`、`docs/eval_b2_report.md`、`docs/gold_b2_review.md`、`docs/backlog.md`
- 大体积离线原始手册与采样缓存：`docs/fuyao-llms.txt`、`docs/fuyao-llms-full.txt`、`samples/`

---

## 二、对照题目要求完成度矩阵

| 题目要求 | 系统实现对应模块 | 核心页面 / 实测指标 |
|---|---|---|
| **1. “同一事件”识别、合并与版本演化** | `S3` 候选召回 + `S4` LLM 语义判同与 24h 归并 + `S6` 状态机演化（`pending / corroborated / confirmed / corrected / denied / disputed`），`v2.3` 支持实时输入文本与历史事件比对归并或新建 `evt_live_*` | `/events`、`/events/[id]`（版本对比 + Diff）；30 事件盲测 `dev` F1 **`0.9526`**、`test` F1 **`0.9515`**、簇纯度 `1.0000` |
| **2. 事实/观点/推测/传闻区分与证据权重** | `rules/tier_and_guard.py` 强制 `E1–E5` 证据分级与 `claim_type` 护栏（`E5` 禁标 `fact`，转载同簇计数不升权，`amount_scope` 分口径隔离绝不误相加） | `/events/[id]`（三轨时间线：事实轨 / 传闻轨 / 观点推断轨）+ 首页右侧 `sticky` Span 原文高亮抽屉；Span 有效率 **`100.00%`** |
| **3. 四维时间处理与状态变更通知** | `rules/time_norm.py` 统一将 `event_time`（含推算标记）、`disclose_time`、`fetch_time`、`last_update_time` 归一化为 UTC（前端北京时间渲染）；`S8` 实现 24 小时合并提醒 | `/events/[id]` 默认一行外露四维时间条 + 详细时差抽屉；`/notices` 变更通知中心（直达 `v1 -> v2` 版本对比） |
| **4. 扶摇 & iFinD MCP 真实数据使用（离线 + 在线）** | **离线冻结**：401 篇 iFinD 公告/新闻/互动易 + 20 家标的扶摇行情快照；**在线工具 (`v2.3`)**：Agent 流式调用 `hexin-ifind-ds-mcp` + 扶摇日线 API 检索任意库外 A 股并支持一键建档 | 首页 `/` 「实时查资讯 (iFinD)」模式 + `/events` 右上角 **「+ 导入情报 / 建档」** 双 Tab 弹窗（贴文/上传 `.txt/.md`/实时查库外标的导入） |
| **5. 可实际操作 Web + 仓库 + README** | Next.js 只读前端 + FastAPI 写入后端 + 人工合并/拆分/结论纠偏/实体消歧闭环（人工锁定 100% 不被重跑覆盖）+ 侧栏底部 **「系统设置 (`API / .env`)」** (`v2.4`) | 全部 7 条路由实时响应；支持评委直接在网页填入自己的 API Key / Base URL 并一键测试连通性 |
| **6. 60–180s 演示脚本、AI 记录与测试说明** | `docs/demo_script_v1.md`（120s 节奏分镜）、`docs/AI_LOG.md`（24 条记录）、`docs/fault_matrix_report.md`（14 类故障降级测试） | `pytest services/pipeline/tests -v` **`32/32 passed`**、全站 `.tsx` 与全库合规词表 0 违规、`SECRET_HITS=0` |

---

## 三、当前已保留环境与接口清单（脱敏说明）

交接包根目录 `.env` 已保留当前可正常工作的运行凭证（**本文档绝不回显明文**），对应 15 项受管配置均可在网页左下角 **「系统设置 (`API / .env`)」** 查看脱敏掩码、单项清除、一键清空、替换为新凭证并双端热重载：

| 分组 | 环境变量名 | 作用说明 | 默认/接入形式 |
|---|---|---|---|
| **大模型 API** | `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | 自由对话、Claim 抽取、归并研判与流式汇总（当前配置 `deepseek-chat`） | 支持任意 OpenAI 兼容网关 URL 与自备 Key |
| **金融数据源** | `IFIND_MCP_URL` / `IFIND_MCP_KEY` | 同花顺 iFinD MCP（`search_notice` + `search_news`）实时公告与资讯检索 | 当前保留已鉴权配置；留空 URL 时回退 `docs/ifind-mcp-config.json` |
| **行情数据** | `FUYAO_BASE_URL` / `HITHINK_FINANCE_API_KEY` | 同花顺扶摇 API 前复权日线行情与财务验证 | 默认 `https://fuyao.aicubes.cn`；当前保留可用 Key |
| **数据库与通信** | `DATABASE_URL` / `DATABASE_URL_READONLY` / `PIPELINE_BASE_URL` / `PIPELINE_API_TOKEN` | Supabase PostgreSQL 读写连接与 Next.js → FastAPI 代理配置 | 当前主库已完成迁移并入库 313 事件；修改 DB 连接串支持热重建连接池 |
| **运行模式** | `DEMO_MODE` / `FAULT_PROFILE` / `APP_TIMEZONE` | 离线缓存开关、故障注入演练与时区（默认 `Asia/Shanghai`） | `DEMO_MODE=true` 时无外网 Key 亦可跑通 1,385 条离线缓存 |

> **提示**：在 Render/Vercel 等只读文件系统的云平台上通过网页「系统设置」修改密钥时，系统会自动同步更新双端进程内存环境变量并立即热生效（重启容器后会恢复云平台控制台配置）。

---

## 四、本地快速验证与一键启动

### 1. 环境初始化（新机器首次运行）
```powershell
# 1) 安装后端依赖
python -m venv .venv
.\.venv\Scripts\pip install -e "./services/pipeline[dev]"

# 2) 安装前端依赖并构建
cd apps/web
npm ci
npm run build
cd ..\..
```

### 2. 运行全量回归测试（验证代码与当前环境完整）
```powershell
$env:PYTHONPATH = "$PWD\services\pipeline"
.\.venv\Scripts\python.exe -m pytest services/pipeline/tests -v
```
> 预期结果：**`32 passed`**（覆盖主链路、14 类故障注入、SSE 流式契约、库外建档与热重载隔离测试、前端合规词表全扫描）。

### 3. 启动双端生产服务
```powershell
# 终端 A（后端 FastAPI，监听 8000）
$env:PYTHONPATH = "$PWD\services\pipeline"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir services/pipeline --host 127.0.0.1 --port 8000

# 终端 B（前端 Next.js，监听 3000）
cd apps/web
npm run start
```
访问 `http://127.0.0.1:3000`（首次请求 `/api/health?wait=1` 可一次预热全部 20 个核心档案详情缓存）。

---

## 五、已知边界与提交提醒

1. **5 类识别边界（已在 `/eval` 诚实公开）**：跨期分笔披露、子公司间接履约、跨年报重复提及、框架与正式合同措辞重叠、标题党与正文矛盾。
2. **数据与版权边界**：iFinD 片段按原文摘要与出处链路展示（标记 `is_excerpt` / `title_only`），英文材料自动标注 `english_unprocessed` 不强行机翻编造，所有数值受 `verify_summary_numbers` 校对。
3. **推仓红线**：上传 GitHub 前务必确认 `.gitignore` 生效、`.env` 未被 `git add`，避免将交接包中保留的真实密钥推送到公开远程仓库；云端部署环境变量请在 Render / Railway 与 Vercel 控制台独立粘贴配置。
