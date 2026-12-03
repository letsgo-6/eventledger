"""规则事件归并基线 1 与读模型批量构建器（Batch 1）。

严格遵守：
- 不变量 #1：event 由底层 raw_docs + claims + merge_decisions + human_overrides 重算得出；
- 不变量 #4：不覆盖 actor='human' 的人工合并决策与 human_overrides 字段修正。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from rules.clustering import (
    best_tier,
    build_rule_one_liner,
    compute_credibility,
    compute_event_state,
)

_TIER_RANK = {"E1": 1, "E2": 2, "E3": 3, "E4": 4, "E5": 5}


def _compute_market_window_from_cache(
    bars_by_code: dict[str, list[dict[str, Any]]],
    thscode: str | None,
    anchor_dt: datetime | None,
) -> dict[str, Any]:
    """从预加载行情字典计算扶摇历史日线窗口（0 额外 DB RTT）。"""
    if not thscode:
        return {"thscode": None, "status": "no_ticker", "bars": [], "window_return_pct": None}

    bars = bars_by_code.get(thscode, [])
    if not bars:
        return {"thscode": thscode, "status": "missing", "bars": [], "window_return_pct": None}

    selected = bars[-60:]
    if anchor_dt is not None:
        anchor_date = anchor_dt.date()
        window_bars = [
            b for b in selected if (anchor_date - timedelta(days=7)) <= b["trade_date"] <= (anchor_date + timedelta(days=14))
        ]
        if len(window_bars) >= 2:
            selected = window_bars

    first_close = float(selected[0]["close_price"]) if selected and selected[0]["close_price"] else None
    last_close = float(selected[-1]["close_price"]) if selected and selected[-1]["close_price"] else None
    ret_pct = (
        round(((last_close - first_close) / first_close) * 100, 2)
        if first_close and last_close and first_close > 0
        else None
    )

    return {
        "thscode": thscode,
        "status": "ok",
        "window_return_pct": ret_pct,
        "disclaimer": "历史区间，不代表未来",
        "bars": [
            {
                "trade_date": b["trade_date"].isoformat(),
                "close_price": float(b["close_price"]) if b["close_price"] is not None else None,
                "volume": float(b["volume"]) if b["volume"] is not None else None,
            }
            for b in selected[-25:]
        ],
    }


def _build_read_model_payload(
    *,
    bars_by_code: dict[str, list[dict[str, Any]]],
    event_row: dict[str, Any],
    claims: list[dict[str, Any]],
    docs_map: dict[str, dict[str, Any]],
    entity_info: dict[str, Any],
    source_degraded_reasons: list[str],
) -> dict[str, Any]:
    source_breakdown = dict(Counter(docs_map[c["doc_id"]]["source_channel"] for c in claims if c["doc_id"] in docs_map))
    tier_breakdown = dict(Counter(c["evidence_tier"] for c in claims))
    market_window = _compute_market_window_from_cache(
        bars_by_code,
        entity_info.get("thscode"),
        event_row["first_disclose_time"],
    )

    sorted_claims = sorted(
        claims,
        key=lambda c: (_TIER_RANK.get(c["evidence_tier"], 9), str(c.get("disclose_time") or "")),
    )

    facts = [
        {
            "text": f"[{c['evidence_tier']}] {c['quote']}",
            "claim_id": c["claim_id"],
            "doc_id": c["doc_id"],
            "evidence_tier": c["evidence_tier"],
        }
        for c in sorted_claims
        if c["claim_type"] == "fact"
    ][:6]

    inferences = [
        {
            "text": f"[{c['evidence_tier']}/{c['claim_type']}] {c['quote']}",
            "claim_id": c["claim_id"],
            "doc_id": c["doc_id"],
            "evidence_tier": c["evidence_tier"],
        }
        for c in sorted_claims
        if c["claim_type"] != "fact"
    ][:6]

    has_e13 = any(c["evidence_tier"] in ("E1", "E2", "E3") for c in claims)
    return {
        "event_id": event_row["event_id"],
        "title": event_row["title"],
        "one_liner": event_row["one_liner"],
        "state": event_row["state"],
        "is_stale": event_row["is_stale"],
        "evidence_tier": event_row["evidence_tier"],
        "credibility": event_row["credibility"],
        "current_version_no": event_row["current_version_no"],
        "degraded": event_row["degraded"],
        "degraded_reasons": source_degraded_reasons,
        "has_valid_evidence": has_e13,
        "entity": entity_info,
        "time_quad": {
            "event_time": event_row["event_time"].isoformat() if event_row["event_time"] else None,
            "disclose_time": event_row["first_disclose_time"].isoformat() if event_row["first_disclose_time"] else None,
            "fetch_time": event_row["fetch_time"].isoformat() if event_row["fetch_time"] else None,
            "update_time": event_row["last_update_time"].isoformat() if event_row["last_update_time"] else None,
            "is_inferred_time": any(bool(c.get("is_inferred_time")) for c in claims),
        },
        "source_breakdown": source_breakdown,
        "tier_breakdown": tier_breakdown,
        "facts": facts,
        "inferences": inferences,
        "unknowns": ["尚未展开跨事件冲突检测与 LLM 一致性复核（Batch 2 启用）"] if not facts else [],
        "market_window": market_window,
        "built_at": datetime.now(UTC).isoformat(),
        "source_version_no": event_row["current_version_no"],
    }


def run_rule_event_build(session: Session, *, run_id: str, degraded_reasons: list[str] | None = None) -> dict[str, Any]:
    """执行规则归并基线 1，批量构建 events、event_members、event_versions(v1) 与 event_read_model。"""
    reasons = list(degraded_reasons or [])
    is_degraded = len(reasons) > 0

    rows = session.execute(
        text(
            """
            SELECT c.claim_id, c.doc_id, c.subject, c.action_code, c.object_text, c.quote,
                   c.span_start, c.span_end, c.claim_type, c.polarity, c.evidence_tier,
                   c.amount_decimal, c.amount_raw, c.amount_scope, c.claim_time, c.is_inferred_time,
                   d.primary_entity_id, d.source_channel, d.publisher, d.title AS doc_title,
                   d.cluster_id, d.disclose_time, d.event_time, d.fetch_time, d.title_only, d.language,
                   e.canonical_name, e.thscode, e.subsector
            FROM claims c
            JOIN raw_docs d ON d.doc_id = c.doc_id
            LEFT JOIN entities e ON e.entity_id = d.primary_entity_id
            ORDER BY d.primary_entity_id ASC, c.action_code ASC, d.disclose_time ASC NULLS LAST, c.claim_id ASC
            """
        )
    ).mappings().all()

    if not rows:
        return {"status": "ok", "events_built": 0}

    # 预加载全部扶摇日线快照到内存
    snap_rows = session.execute(
        text(
            """
            SELECT thscode, trade_date, close_price, volume
            FROM market_snapshots
            ORDER BY thscode ASC, trade_date ASC
            """
        )
    ).mappings().all()
    bars_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sr in snap_rows:
        bars_by_code[sr["thscode"]].append(dict(sr))

    human_locked = {
        r["claim_id"]: r["event_id"]
        for r in session.execute(
            text("SELECT claim_id, event_id FROM event_members WHERE source = 'human'")
        ).mappings()
    }

    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    docs_map: dict[str, dict[str, Any]] = {}
    for r in rows:
        rd = dict(r)
        rd["has_quant"] = rd["amount_decimal"] is not None
        docs_map[rd["doc_id"]] = rd
        eid_key = rd["primary_entity_id"] or "unknown"
        act_key = rd["action_code"] or "general"
        buckets[(eid_key, act_key)].append(rd)

    event_groups: list[tuple[str, list[dict[str, Any]]]] = []
    for (ent_id, act_code), items in buckets.items():
        sub_clusters: list[list[dict[str, Any]]] = []
        for item in items:
            if item["claim_id"] in human_locked:
                continue
            dt = item["disclose_time"]
            placed = False
            for sc in sub_clusters:
                ref_dt = sc[0]["disclose_time"]
                if dt is None or ref_dt is None or abs((dt - ref_dt).days) <= 45:
                    sc.append(item)
                    placed = True
                    break
            if not placed:
                sub_clusters.append([item])

        for idx, sc in enumerate(sub_clusters):
            clean_ent = ent_id.replace("ent_", "").lower()
            event_id = f"evt_{clean_ent}_{act_code}_{idx + 1:02d}"
            event_groups.append((event_id, sc))

    session.execute(text("DELETE FROM event_members WHERE source != 'human'"))
    session.execute(text("UPDATE claims SET event_id = NULL WHERE claim_id NOT IN (SELECT claim_id FROM event_members WHERE source = 'human')"))

    now_utc = datetime.now(UTC)
    action_title_map = {
        "rumor_clarify": "市场传闻与澄清追踪",
        "correction": "公告及数据更正追踪",
        "contract_framework": "合作框架与合同订单",
        "earnings": "业绩预告与经营披露",
        "capital_op": "股份回购与资本运作",
        "product_tech": "产品发布与技术进展",
        "general": "公司动态与资讯",
    }

    event_params: list[dict[str, Any]] = []
    member_params: list[dict[str, Any]] = []
    claim_evt_updates: list[dict[str, Any]] = []
    version_params: list[dict[str, Any]] = []
    read_model_params: list[dict[str, Any]] = []

    for event_id, group_claims in event_groups:
        sample = group_claims[0]
        ent_id = sample["primary_entity_id"]
        ent_name = sample["canonical_name"] or "未识别标的"
        act_code = sample["action_code"]

        tiers = [c["evidence_tier"] for c in group_claims]
        top_tier = best_tier(tiers)
        e1_claims = [c for c in group_claims if c["evidence_tier"] == "E1"]
        anchor = (e1_claims[0] if e1_claims else group_claims[0])["claim_id"]

        strongest_claims = [c for c in group_claims if c["evidence_tier"] == top_tier and c["disclose_time"] is not None]
        first_disclose = min((c["disclose_time"] for c in strongest_claims), default=sample["disclose_time"])
        ev_times = [c["event_time"] for c in group_claims if c["event_time"] is not None]
        event_time = min(ev_times) if ev_times else None
        fetch_time = max((c["fetch_time"] for c in group_claims if c["fetch_time"] is not None), default=now_utc)

        state = compute_event_state(group_claims, open_conflict_count=0)
        credibility = compute_credibility(group_claims, 0, 0, is_degraded)
        one_liner = build_rule_one_liner(ent_name, act_code, state, group_claims)
        title = f"{ent_name} · {action_title_map.get(act_code, '投资事件')}"

        event_params.append(
            {
                "eid": event_id,
                "peid": ent_id,
                "anchor": anchor,
                "title": title,
                "one_liner": one_liner,
                "state": state,
                "tier": top_tier,
                "cred": credibility,
                "deg": is_degraded,
                "reasons": json.dumps(reasons, ensure_ascii=False),
                "fdt": first_disclose,
                "edt": event_time,
                "ft": fetch_time,
                "lut": first_disclose or now_utc,
            }
        )

        for c in group_claims:
            member_params.append({"cid": c["claim_id"], "eid": event_id})
            claim_evt_updates.append({"cid": c["claim_id"], "eid": event_id})

        version_params.append(
            {
                "eid": event_id,
                "state": state,
                "one_liner": one_liner,
                "tier": top_tier,
                "trig": anchor,
                "diff": json.dumps(
                    {"added": [c["claim_id"] for c in group_claims[:5]], "overturned": [], "replaced": []},
                    ensure_ascii=False,
                ),
            }
        )

        payload = _build_read_model_payload(
            bars_by_code=bars_by_code,
            event_row={
                "event_id": event_id,
                "title": title,
                "one_liner": one_liner,
                "state": state,
                "is_stale": False,
                "evidence_tier": top_tier,
                "credibility": credibility,
                "current_version_no": 1,
                "degraded": is_degraded,
                "first_disclose_time": first_disclose,
                "event_time": event_time,
                "fetch_time": fetch_time,
                "last_update_time": first_disclose or now_utc,
            },
            claims=group_claims,
            docs_map=docs_map,
            entity_info={
                "entity_id": ent_id,
                "canonical_name": ent_name,
                "thscode": sample["thscode"],
                "subsector": sample["subsector"],
            },
            source_degraded_reasons=reasons,
        )
        read_model_params.append(
            {
                "eid": event_id,
                "vno": 1,
                "payload": json.dumps(payload, ensure_ascii=False),
                "deg": is_degraded,
            }
        )

    if event_params:
        session.execute(
            text(
                """
                INSERT INTO events (
                    event_id, primary_entity_id, anchor_claim_id, title, one_liner,
                    state, is_stale, evidence_tier, credibility, current_version_no,
                    degraded, degraded_reasons, first_disclose_time, event_time, fetch_time, last_update_time
                ) VALUES (
                    :eid, :peid, :anchor, :title, :one_liner,
                    :state, FALSE, :tier, :cred, 1,
                    :deg, CAST(:reasons AS jsonb), :fdt, :edt, :ft, :lut
                )
                ON CONFLICT (event_id) DO UPDATE SET
                    anchor_claim_id = EXCLUDED.anchor_claim_id,
                    title = EXCLUDED.title,
                    one_liner = EXCLUDED.one_liner,
                    state = EXCLUDED.state,
                    evidence_tier = EXCLUDED.evidence_tier,
                    credibility = EXCLUDED.credibility,
                    degraded = EXCLUDED.degraded,
                    degraded_reasons = EXCLUDED.degraded_reasons,
                    first_disclose_time = EXCLUDED.first_disclose_time,
                    event_time = EXCLUDED.event_time,
                    fetch_time = EXCLUDED.fetch_time,
                    last_update_time = EXCLUDED.last_update_time
                """
            ),
            event_params,
        )

    if member_params:
        session.execute(
            text(
                """
                INSERT INTO event_members (claim_id, event_id, source)
                VALUES (:cid, :eid, 'rule')
                ON CONFLICT (claim_id) DO UPDATE SET event_id = EXCLUDED.event_id
                """
            ),
            member_params,
        )

    if claim_evt_updates:
        session.execute(
            text(
                """
                UPDATE claims AS c
                SET event_id = v.eid
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(cid TEXT, eid TEXT)
                WHERE c.claim_id = v.cid
                """
            ),
            {"rows_json": json.dumps(claim_evt_updates, ensure_ascii=False)},
        )

    if version_params:
        session.execute(
            text(
                """
                INSERT INTO event_versions (
                    event_id, version_no, state_before, state_after,
                    one_liner_before, one_liner_after, evidence_tier_before, evidence_tier_after,
                    trigger_claim_id, diff_json, actor
                ) VALUES (
                    :eid, 1, NULL, :state, NULL, :one_liner, NULL, :tier,
                    :trig, CAST(:diff AS jsonb), 'pipeline_rule_v1'
                )
                ON CONFLICT (event_id, version_no) DO NOTHING
                """
            ),
            version_params,
        )

    if read_model_params:
        session.execute(
            text(
                """
                INSERT INTO event_read_model (event_id, source_version_no, payload_json, degraded, built_at)
                VALUES (:eid, :vno, CAST(:payload AS jsonb), :deg, NOW())
                ON CONFLICT (event_id) DO UPDATE SET
                    source_version_no = EXCLUDED.source_version_no,
                    payload_json = EXCLUDED.payload_json,
                    degraded = EXCLUDED.degraded,
                    built_at = EXCLUDED.built_at
                """
            ),
            read_model_params,
        )

    return {"status": "ok", "events_built": len(event_params)}
