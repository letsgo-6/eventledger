# Batch 4 十四条异常注入与实测报告（Fault Matrix）

> 对齐《EventLedger 开发架构与施工批次 v1.0》§10.1–§10.2：全量 14 条异常均已覆盖自动化测试或实库/UI 暴露，**0 次静默生成“正常”结论**。

---

## 一、14 条异常“预期 vs 实测”对照表

| # | 异常场景 | 预期行为 | 实测结果 | 证据位置 / 路由 |
|---|---|---|---|---|
| 1 | iFinD 超时 | 健康条红 + `fetch_status=failed` + `SOURCE_TIMEOUT` + 不写空结果 | **通过**：`run_s0_ingest(fault_profile="SOURCE_TIMEOUT")` 返回 `status="failed"` 并落 `fetch_status_log` | [s0_ingest.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/pipeline/s0_ingest.py)、`/dev/states` |
| 2 | 接口 200 但空 | 区分真无公告与接口降级，靠 `fetch_status=partial` + `upstream_meta` | **通过**：`SOURCE_EMPTY_DEGRADED` 记录 `http_status=200, fetch_status="partial", error_code="SOURCE_EMPTY"` | [test_b4_faults_and_compliance.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/tests/test_b4_faults_and_compliance.py) |
| 3 | 仅标题无正文 | title-only 抽取 + 证据等级降一档 + UI 标“仅标题” | **通过**：`kuaicha_notice_meta` / `title_only=True` 从 `E2` 降至 `E3`，右侧边界卡标“仅标题 · 降一档” | [tier_and_guard.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/rules/tier_and_guard.py)、`/events/[id]` |
| 4 | 旧闻重发 | `event_time << fetch_time` 识别，标 `is_reprint=TRUE`，不计新证据 | **通过**：S1 对历史异常时戳（如 `19700122`）及超 180 天旧闻自动标 `is_reprint`，UI 显式提示 | [s1_normalize.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/pipeline/s1_normalize.py) |
| 5 | 标题与正文矛盾 | 冲突命中，`state=disputed` | **通过**：状态机最高优先级命中 `open_conflict_count > 0 -> disputed`，P2 冲突对照卡并列展示 | [clustering.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/rules/clustering.py) |
| 6 | 传闻与否认字面相似 | 相反极性不合并为同一 claim，触发版本 `pending -> denied` | **通过**：`assertion_groups` 严格按极性隔离，光迅/行云演示链 `v1 -> v2` 触发 Diff“推翻旧断言” | [test_b2_pipeline.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/tests/test_b2_pipeline.py) |
| 7 | 简称撞车 | 展示全部候选，严禁默认选择 | **通过**：`doc_0245` 简称「曙光」入 `entity_mentions` (`unresolved`)，`/audit#disambiguation` 单选无默认值 | `/audit#disambiguation`、`/dev/states` |
| 8 | 模糊时间“近期” | `is_inferred_time=true` + UI 显式前缀“约” | **通过**：`infer_event_time` 标 `is_inferred=True`，`TimeQuad` 组件显式显示“约” | [TimeQuad.tsx](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/apps/web/components/TimeQuad.tsx) |
| 9 | LLM 非法 JSON / 超时 | 重试 2 次后显式 `degraded=true`，落 `audit_log` 并 UI 横幅可见 | **通过**：`LLM_TIMEOUT` / `LLM_INVALID_JSON` 注入回退规则判定，S7 实测 2 例失效事件显式标黄 | [client.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/llm/client.py)、[HealthBar.tsx](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/apps/web/components/HealthBar.tsx) |
| 10 | 广泛转载无一手来源 | 全判 E5，固定“未经证实，仅作线索”，转载不升权 | **通过**：10 篇同内容转载 `independent_cluster_count=1`、`best_tier='E5'`、`is_corroborated=False` | [test_b4_faults_and_compliance.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/tests/test_b4_faults_and_compliance.py) |
| 11 | 英文/海外材料 | 显式标“未处理”，不静默翻译，不生成 claims | **通过**：DB 中 4 篇 NVDA 10-Q 英文文档生成 `0` 条 claims，右栏标“英文材料 · 未处理” | `/events/evt_300308_sz_general_01` |
| 12 | 人工合并/修正后重跑 | 人工结果优先，S4/S6/S7 重跑不得覆盖 | **通过**：实库事务测试与 `skipped_due_to_human` 审计 100% 保留人工成员、覆盖字段与历史版本 | [test_b3_human_and_eval.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/tests/test_b3_human_and_eval.py) |
| 13 | 金额口径混淆 | `amount_scope` 必填，并列展示，禁止相加 | **通过**：`framework (100亿)` 与 `new (1亿)` 分栏并列显示 | `EventDetailWorkspace.tsx` |
| 14 | 媒体改写同一公告 | 归入同一 `doc_cluster`，独立来源计数按簇计 | **通过**：`clu_0166`/`clu_0038` 各聚 9 篇改写仅计 1 独立簇，UI 标“独立信源簇 N 个 / 共 M 篇” | [s1_normalize.py](file:///C:/Users/%E8%B5%B5%E6%96%87%E6%B5%A9/OneDrive/%E6%A1%8C%E9%9D%A2/%E5%90%8C%E8%8A%B1%E9%A1%BA%E6%9C%80%E7%BB%88%E7%89%88/services/pipeline/pipeline/s1_normalize.py) |

---

## 二、现场可复现 3 条故障注入指令

```powershell
# 复现 1：iFinD 源超时（通过 HTTP Header 注入，立即返回 failed + 红色健康条数据源）
Invoke-RestMethod -Method POST -Uri "http://127.0.0.1:8000/v1/runs" `
  -Headers @{"Content-Type"="application/json"; "X-Fault-Profile"="SOURCE_TIMEOUT"} `
  -Body '{"scope":"sync"}'

# 复现 2：LLM 返回非法 JSON（触发 2 次重试后显式降级为规则结论与 degraded_items）
Invoke-RestMethod -Method POST -Uri "http://127.0.0.1:8000/v1/runs" `
  -Headers @{"Content-Type"="application/json"; "X-Fault-Profile"="LLM_INVALID_JSON"} `
  -Body '{"scope":"summarize"}'

# 复现 3：打开状态陈列室直观展示全量 11 种异常与边界 UI
# 浏览器访问 http://127.0.0.1:3000/dev/states
```
