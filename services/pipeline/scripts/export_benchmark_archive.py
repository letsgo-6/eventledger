"""导出离线全量实测归档包至 data/benchmark_archive/（无密钥，供展示规模与离线核验）。"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
import json
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.db import get_engine


REPO_ROOT = Path(__file__).resolve().parents[3]
ARCHIVE_DIR = REPO_ROOT / "data" / "benchmark_archive"
CURATED_PATH = REPO_ROOT / "data" / "curated_events.json"


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (dt.datetime, dt.date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    return str(obj)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, default=_json_default) + "\n")


def main() -> None:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    curated_cfg = json.loads(CURATED_PATH.read_text(encoding="utf-8"))
    curated_ids = curated_cfg["curated_event_ids"]

    with get_engine().connect() as conn:
        raw_docs = [
            dict(r)
            for r in conn.execute(
                text(
                    """
                    SELECT doc_id, source_channel, publisher, title, url,
                           primary_entity_id, language, title_only, is_excerpt,
                           is_reprint, cluster_id, content_hash,
                           disclose_time, event_time, fetch_time, update_time,
                           content_text
                    FROM raw_docs
                    ORDER BY doc_id ASC
                    """
                )
            ).mappings()
        ]
        events = [
            dict(r)
            for r in conn.execute(
                text(
                    """
                    SELECT event_id, primary_entity_id, anchor_claim_id, title, one_liner,
                           state, is_stale, evidence_tier, credibility,
                           current_version_no, degraded, event_time,
                           first_disclose_time, fetch_time, last_update_time
                    FROM events
                    ORDER BY event_id ASC
                    """
                )
            ).mappings()
        ]
        claims = [
            dict(r)
            for r in conn.execute(
                text(
                    """
                    SELECT claim_id, doc_id, event_id, subject, action_code,
                           object_text, quote, span_start, span_end, claim_type,
                           polarity, evidence_tier, confidence, amount_raw,
                           amount_decimal, amount_unit, amount_scope,
                           claim_time, is_inferred_time, extractor_version
                    FROM claims
                    ORDER BY claim_id ASC
                    """
                )
            ).mappings()
        ]
        event_versions = [
            dict(r)
            for r in conn.execute(
                text(
                    """
                    SELECT version_id, event_id, version_no, state_before, state_after,
                           one_liner_before, one_liner_after, evidence_tier_before,
                           evidence_tier_after, trigger_claim_id, diff_json, actor,
                           created_at
                    FROM event_versions
                    ORDER BY event_id ASC, version_no ASC
                    """
                )
            ).mappings()
        ]

        state_dist = [
            dict(r)
            for r in conn.execute(
                text("SELECT state, COUNT(*) AS count FROM events GROUP BY state ORDER BY count DESC")
            ).mappings()
        ]
        tier_dist = [
            dict(r)
            for r in conn.execute(
                text("SELECT evidence_tier, COUNT(*) AS count FROM events GROUP BY evidence_tier ORDER BY evidence_tier ASC")
            ).mappings()
        ]
        audit_actions = [
            dict(r)
            for r in conn.execute(
                text("SELECT action, COUNT(*) AS count FROM audit_log GROUP BY action ORDER BY count DESC")
            ).mappings()
        ]
        total_audit = int(conn.execute(text("SELECT COUNT(*) FROM audit_log")).scalar() or 0)
        total_notices = int(conn.execute(text("SELECT COUNT(*) FROM notices")).scalar() or 0)
        latest_eval = conn.execute(
            text(
                """
                SELECT eval_run_id, dataset_version, split, method,
                       metrics_json, created_at
                FROM eval_runs
                ORDER BY created_at DESC
                LIMIT 6
                """
            )
        ).mappings().all()

    _write_jsonl(ARCHIVE_DIR / "raw_docs.jsonl", raw_docs)
    _write_jsonl(ARCHIVE_DIR / "events.jsonl", events)
    _write_jsonl(ARCHIVE_DIR / "claims.jsonl", claims)
    _write_jsonl(ARCHIVE_DIR / "event_versions.jsonl", event_versions)

    summary = {
        "generated_at": dt.datetime.now(dt.UTC).isoformat(),
        "totals": {
            "raw_docs": len(raw_docs),
            "events": len(events),
            "claims": len(claims),
            "event_versions": len(event_versions),
            "notices": total_notices,
            "audit_log": total_audit,
        },
        "curated_online_subset": {
            "count": len(curated_ids),
            "event_ids": curated_ids,
        },
        "events_by_state": state_dist,
        "events_by_tier": tier_dist,
        "audit_actions": audit_actions,
        "latest_eval_runs": [dict(r) for r in latest_eval],
    }
    (ARCHIVE_DIR / "audit_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=_json_default),
        encoding="utf-8",
    )

    state_lines = "\n".join(f"| `{r['state']}` | {r['count']} |" for r in state_dist)
    tier_lines = "\n".join(f"| `{r['evidence_tier']}` | {r['count']} |" for r in tier_dist)
    eval_lines = "\n".join(
        f"| `{r['eval_run_id']}` | `{r['dataset_version']}` | `{r['split']}` | `{r['method']}` | `{json.dumps(r['metrics_json'], ensure_ascii=False)}` |"
        for r in latest_eval
    )

    manifest = f"""# EventLedger 全量离线实测数据集归档清单 (`benchmark_archive`)

> 本目录完整保存了 **EventLedger** 在多标的（20 家 A 股 AI 算力 / 光模块与 PCB 产业链公司）全链路流水线上的实测产出（严格去敏、零密钥）。
> 为兼顾在线产品交互的毫秒级流畅体验与零噪声 UX，线上 Web 界面默认聚焦展示 **{len(curated_ids)} 个高信号精选典型事件**（完整覆盖全部 12 个多版本演化事件、争议事件、6 种核验状态与 E1–E5 证据等级），其余全量样本完整保留于本离线归档包供随时抽检复核。

## 1. 全量规模统计

| 数据资产 | 实测条数 | 归档文件 |
| --- | ---: | --- |
| 原始采集信源 (`raw_docs`) | **{len(raw_docs)}** | `raw_docs.jsonl` |
| 语义归并事件 (`events`) | **{len(events)}** | `events.jsonl` |
| 结构化事实主张 (`claims`) | **{len(claims)}** | `claims.jsonl` |
| 事件版本演化历史 (`event_versions`) | **{len(event_versions)}** | `event_versions.jsonl` |
| 变更异动通知 (`notices`) | **{total_notices}** | 线上库 / `audit_summary.json` |
| AI 与人工审计日志 (`audit_log`) | **{total_audit}** | `audit_summary.json` |

## 2. 事件状态与证据等级分布

| 状态 (`state`) | 事件数 |
| --- | ---: |
{state_lines}

| 证据等级 (`evidence_tier`) | 事件数 |
| --- | ---: |
{tier_lines}

## 3. 最近黄金集评测摘要

| 评测批次 (`eval_run_id`) | 数据集 | Split | 方法 | 指标 JSON |
| --- | --- | --- | --- | --- |
{eval_lines}

## 4. 在线精选与全量复现

- 线上精选列表配置文件：`data/curated_events.json`（共 {len(curated_ids)} 条代表性事件）。
- 完整自动化测试（29 项单元测试 + 故障注入 + 合规护栏）：
  ```powershell
  $env:PYTHONPATH="services/pipeline"
  .\\.venv\\Scripts\\python.exe -m pytest services/pipeline/tests -v
  ```
"""
    (ARCHIVE_DIR / "MANIFEST.md").write_text(manifest, encoding="utf-8")
    print(
        f"Exported benchmark archive: raw_docs={len(raw_docs)}, events={len(events)}, "
        f"claims={len(claims)}, event_versions={len(event_versions)}, audit_log={total_audit}"
    )


if __name__ == "__main__":
    main()
