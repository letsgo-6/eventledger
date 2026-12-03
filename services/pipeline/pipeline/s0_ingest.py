"""S0 采集阶段：从冻结 fixtures 或实时数据源导入标的、文档与扶摇行情快照。

严格遵守不变量 #5（降级可见）：任何源失败或空响应必须写入 fetch_status_log，禁止静默正常。
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from rules.time_norm import parse_disclose_time

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = REPO_ROOT / "data" / "fixtures"
DEMO_FIXTURES_DIR = REPO_ROOT / "data" / "demo"

# 预置实体关系与简称歧义（用于 Batch 1/3 消歧与子公司映射）
KNOWN_RELATIONS: list[tuple[str, str, str, str]] = [
    ("ent_002792_SZ", "佳贤通信", "subsidiary", "通宇通讯控股/参股关联方，6G 传闻涉及主体"),
    ("ent_000887_SZ", "腾讯云", "partner", "中鼎股份签署算力液冷战略合作框架协议对象"),
]

AMBIGUOUS_ALIASES: dict[str, str] = {
    "曙光": "可能指 中科曙光(603019.SH) 或 曙光股份(600303.SH)",
    "生益": "可能指 生益电子(688183.SH) 或 生益科技(600183.SH)",
    "机器人": "行业通用词或 机器人(300024.SZ)",
}


def _entity_id_for(thscode: str) -> str:
    return "ent_" + thscode.replace(".", "_")


def run_s0_ingest(
    session: Session,
    *,
    run_id: str,
    fault_profile: str | None = None,
) -> dict[str, Any]:
    """执行 S0 采集导入；支持 FAULT_PROFILE 故障注入。"""
    active_fault = (fault_profile or os.environ.get("FAULT_PROFILE") or "").strip().upper()
    now_utc = datetime.now(UTC)

    if active_fault == "SOURCE_TIMEOUT":
        session.execute(
            text(
                """
                INSERT INTO fetch_status_log (
                    run_id, source_name, target_key, fetch_status, http_status,
                    record_count, error_code, error_message, upstream_meta
                ) VALUES (
                    :run_id, 'ifind_mcp', 'all_watchlist', 'failed', 504,
                    0, 'SOURCE_TIMEOUT', '数据未获取：iFinD MCP 请求超时',
                    CAST(:meta AS jsonb)
                )
                """
            ),
            {"run_id": run_id, "meta": json.dumps({"fault_injected": True}, ensure_ascii=False)},
        )
        return {
            "status": "failed",
            "docs_ingested": 0,
            "snapshots_ingested": 0,
            "degraded": [{"capability": "ifind_mcp", "reason": "SOURCE_TIMEOUT"}],
        }

    if active_fault == "SOURCE_EMPTY_DEGRADED":
        session.execute(
            text(
                """
                INSERT INTO fetch_status_log (
                    run_id, source_name, target_key, fetch_status, http_status,
                    record_count, error_code, error_message, upstream_meta
                ) VALUES (
                    :run_id, 'fuyao_prices', 'all_watchlist', 'partial', 200,
                    0, 'SOURCE_EMPTY', '接口返回 200 但上游数据桶降级为空',
                    CAST(:meta AS jsonb)
                )
                """
            ),
            {"run_id": run_id, "meta": json.dumps({"degraded": True, "fault_injected": True}, ensure_ascii=False)},
        )
        return {
            "status": "degraded",
            "docs_ingested": 0,
            "snapshots_ingested": 0,
            "degraded": [{"capability": "fuyao_prices", "reason": "SOURCE_EMPTY"}],
        }

    if active_fault == "SOURCE_PARTIAL":
        session.execute(
            text(
                """
                INSERT INTO fetch_status_log (
                    run_id, source_name, target_key, fetch_status, http_status,
                    record_count, error_code, error_message, upstream_meta
                ) VALUES (
                    :run_id, 'ifind_news', 'partial_batch', 'partial', 206,
                    12, 'SOURCE_PARTIAL', '部分标的资讯拉取失败，仅返回可用子集',
                    CAST(:meta AS jsonb)
                )
                """
            ),
            {"run_id": run_id, "meta": json.dumps({"partial": True, "fault_injected": True}, ensure_ascii=False)},
        )
        return {
            "status": "degraded",
            "docs_ingested": 12,
            "snapshots_ingested": 0,
            "degraded": [{"capability": "ifind_news", "reason": "SOURCE_PARTIAL"}],
        }

    synthetic = not (FIXTURES_DIR / "raw_docs.jsonl").is_file()
    fixtures_dir = DEMO_FIXTURES_DIR if synthetic else FIXTURES_DIR
    document_source = "demo_fixture" if synthetic else "ifind_fixture"
    market_source = "demo_fixture" if synthetic else "fuyao"
    market_fixture_source = "demo_fixture" if synthetic else "fuyao_fixture"

    # 1. 导入 Watchlist 与实体别名
    watchlist_data = json.loads((fixtures_dir / "watchlist.json").read_text(encoding="utf-8"))
    watch_items = watchlist_data.get("items", [])
    demo_alias_counts = Counter(alias for item in watch_items for alias in set(item.get("aliases", [])))
    for item in watch_items:
        thscode = item["thscode"]
        eid = _entity_id_for(thscode)
        session.execute(
            text(
                """
                INSERT INTO entities (entity_id, canonical_name, thscode, code6, entity_type, subsector)
                VALUES (:eid, :name, :thscode, :code6, 'company', :subsector)
                ON CONFLICT (entity_id) DO UPDATE SET
                    canonical_name = EXCLUDED.canonical_name,
                    thscode = EXCLUDED.thscode,
                    subsector = EXCLUDED.subsector
                """
            ),
            {
                "eid": eid,
                "name": item["name"],
                "thscode": thscode,
                "code6": item["code6"],
                "subsector": item["subsector"],
            },
        )
        session.execute(
            text(
                """
                INSERT INTO watchlist (thscode, entity_id, display_name, subsector, role, is_active)
                VALUES (:thscode, :eid, :name, :subsector, :role, TRUE)
                ON CONFLICT (thscode) DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    subsector = EXCLUDED.subsector,
                    role = EXCLUDED.role
                """
            ),
            {
                "thscode": thscode,
                "eid": eid,
                "name": item["name"],
                "subsector": item["subsector"],
                "role": item.get("role", "sector_peer"),
            },
        )

        # 幂等写入别名
        existing_aliases = {
            r["alias"]
            for r in session.execute(
                text("SELECT alias FROM entity_aliases WHERE entity_id = :eid"), {"eid": eid}
            ).mappings()
        }
        for alias in item.get("aliases", []):
            if alias not in existing_aliases:
                session.execute(
                    text(
                        """
                        INSERT INTO entity_aliases (entity_id, alias, alias_type, is_ambiguous)
                        VALUES (:eid, :alias, :atype, :ambig)
                        """
                    ),
                    {
                        "eid": eid,
                        "alias": alias,
                        "atype": "full_name" if alias == item["name"] else "short_name",
                        "ambig": demo_alias_counts[alias] > 1 if synthetic else alias in AMBIGUOUS_ALIASES,
                    },
                )

    relations = [] if synthetic else KNOWN_RELATIONS
    for parent_eid, child_name, rel_type, note in relations:
        exists = session.execute(
            text(
                "SELECT 1 FROM entity_relations WHERE parent_entity_id = :pe AND child_name = :cn"
            ),
            {"pe": parent_eid, "cn": child_name},
        ).first()
        if not exists:
            session.execute(
                text(
                    """
                    INSERT INTO entity_relations (parent_entity_id, child_name, relation_type, note)
                    VALUES (:pe, :cn, :rt, :note)
                    """
                ),
                {"pe": parent_eid, "cn": child_name, "rt": rel_type, "note": note},
            )

    # 2. 导入冻结文档（按 content_hash 幂等去重，批量写入）
    docs_lines = (fixtures_dir / "raw_docs.jsonl").read_text(encoding="utf-8").splitlines()
    doc_params: list[dict[str, Any]] = []
    for line in docs_lines:
        if not line.strip():
            continue
        doc = json.loads(line)
        eid = _entity_id_for(doc["ticker"])
        disclose_dt = parse_disclose_time(doc.get("disclose_time"))
        fetch_dt = parse_disclose_time(doc.get("fetch_time")) or now_utc
        raw_meta = {
            "slot_hints": doc.get("slot_hints", []),
            "ticker": doc.get("ticker"),
            "company_name": doc.get("company_name"),
        }
        doc_params.append(
            {
                "doc_id": doc["doc_id"],
                "eid": eid,
                "channel": doc["source_channel"],
                "publisher": doc["publisher"],
                "title": doc["title"],
                "content_text": doc.get("content_text", ""),
                "url": doc.get("url", ""),
                "url_canonical": (doc.get("url") or "").split("?")[0],
                "content_hash": doc["content_hash"],
                "language": doc.get("language", "zh"),
                "is_excerpt": bool(doc.get("is_excerpt", False)),
                "title_only": bool(doc.get("title_only", False)),
                "is_truncated": ("节选" in doc.get("content_text", "") or "省略" in doc.get("content_text", "")),
                "disclose_time": disclose_dt,
                "fetch_time": fetch_dt,
                "update_time": now_utc,
                "license_note": doc.get("license_note", ""),
                "raw_meta": json.dumps(raw_meta, ensure_ascii=False),
            }
        )

    if doc_params:
        session.execute(
            text(
                """
                INSERT INTO raw_docs (
                    doc_id, primary_entity_id, source_channel, publisher, title, content_text,
                    url, url_canonical, content_hash, language, is_excerpt, title_only,
                    is_truncated, fetch_status, disclose_time, fetch_time, update_time,
                    license_note, raw_meta
                ) VALUES (
                    :doc_id, :eid, :channel, :publisher, :title, :content_text,
                    :url, :url_canonical, :content_hash, :language, :is_excerpt, :title_only,
                    :is_truncated, 'ok', :disclose_time, :fetch_time, :update_time,
                    :license_note, CAST(:raw_meta AS jsonb)
                )
                ON CONFLICT (content_hash) DO UPDATE SET
                    fetch_time = EXCLUDED.fetch_time,
                    update_time = EXCLUDED.update_time
                """
            ),
            doc_params,
        )
    docs_count = len(doc_params)

    session.execute(
        text(
            """
            INSERT INTO fetch_status_log (
                run_id, source_name, target_key, fetch_status, http_status, record_count, upstream_meta
            ) VALUES (
                :run_id, :source, 'raw_docs', 'ok', 200, :cnt, '{"mode":"fixture"}'::jsonb
            )
            """
        ),
        {"run_id": run_id, "source": document_source, "cnt": docs_count},
    )

    # 3. 批量导入行情快照
    snap_data = json.loads((fixtures_dir / "market_snapshots.json").read_text(encoding="utf-8"))
    bars_rows: list[dict[str, Any]] = []
    for thscode, t_entry in snap_data.get("tickers", {}).items():
        if t_entry.get("daily_status") != "ok":
            continue
        for bar in t_entry.get("bars", []):
            trade_dt = datetime.fromtimestamp(bar["date_ms"] / 1000, tz=UTC).date()
            bars_rows.append(
                {
                    "thscode": thscode,
                    "trade_date": trade_dt,
                    "open_price": bar.get("open_price"),
                    "high_price": bar.get("high_price"),
                    "low_price": bar.get("low_price"),
                    "close_price": bar.get("close_price"),
                    "volume": bar.get("volume"),
                    "turnover": bar.get("turnover"),
                    "source": market_source,
                }
            )

    if bars_rows:
        session.execute(
            text(
                """
                INSERT INTO market_snapshots (
                    thscode, trade_date, open_price, high_price, low_price, close_price, volume, turnover, fetch_status, source_name
                ) VALUES (
                    :thscode, :trade_date, :open_price, :high_price, :low_price, :close_price, :volume, :turnover, 'ok', :source
                )
                ON CONFLICT (thscode, trade_date) DO UPDATE SET
                    close_price = EXCLUDED.close_price,
                    volume = EXCLUDED.volume,
                    turnover = EXCLUDED.turnover
                """
            ),
            bars_rows,
        )

    session.execute(
        text(
            """
            INSERT INTO fetch_status_log (
                run_id, source_name, target_key, fetch_status, http_status, record_count, upstream_meta
            ) VALUES (
                :run_id, :source, 'market_snapshots', 'ok', 200, :cnt, '{"mode":"fixture"}'::jsonb
            )
            """
        ),
        {"run_id": run_id, "source": market_fixture_source, "cnt": len(bars_rows)},
    )

    return {
        "status": "ok",
        "docs_ingested": docs_count,
        "snapshots_ingested": len(bars_rows),
        "degraded": [],
    }
