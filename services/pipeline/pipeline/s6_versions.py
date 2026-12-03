"""S6 状态机与版本演化阶段：按时间序生成 v1→v2→... 版本快照、diff_json 与 stale 时效覆盖态。

严格遵守 §5.4–§5.5：
- 新建版本仅在 state 变化、one_liner 变化或被采信(E1–E3)证据变化时触发；新增 E4/E5 线索不建版本；
- stale 作为时效覆盖态（框架 90 天 / 意向 180 天 / 一般 30 天），不覆盖底层事实状态。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from rules.clustering import (
    best_tier,
    build_rule_one_liner,
    classify_action_code,
    compute_credibility,
    compute_event_state,
)

# 与冻结数据基线时间对齐（2026-12-02 UTC）
REFERENCE_NOW_UTC = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)


def compute_version_history_for_event(
    *,
    event_id: str,
    entity_name: str,
    claims: list[dict[str, Any]],
    open_conflict_count: int,
) -> list[dict[str, Any]]:
    """按 disclose_time 日期桶时间序重放，构建事件版本演进列表（v1..vn）。"""
    # 按披露日期分批（同一日聚合为一轮披露观察）
    by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in claims:
        dt = c.get("disclose_time")
        day_key = dt.strftime("%Y-%m-%d") if dt else "1970-01-01"
        by_day[day_key].append(c)

    sorted_days = sorted(by_day.keys())
    accumulated: list[dict[str, Any]] = []
    versions: list[dict[str, Any]] = []

    prev_state: str | None = None
    prev_tier: str | None = None
    prev_one_liner: str | None = None
    prev_accepted_ids: set[str] = set()

    for idx, day_key in enumerate(sorted_days):
        batch = by_day[day_key]
        accumulated.extend(batch)
        is_last_batch = idx == len(sorted_days) - 1

        # 仅在最后一轮纳入 open_conflict_count（若存在）
        cur_open = open_conflict_count if is_last_batch else 0
        cur_state = compute_event_state(accumulated, open_conflict_count=cur_open)
        cur_tier = best_tier([c["evidence_tier"] for c in accumulated if c.get("evidence_tier")])
        act_code = classify_action_code(batch[0].get("doc_title") or "", batch[0]["quote"])
        cur_one_liner = build_rule_one_liner(entity_name, act_code, cur_state, accumulated)

        accepted_ids = {
            c["claim_id"] for c in accumulated if c.get("evidence_tier") in ("E1", "E2", "E3")
        }
        new_accepted = sorted(accepted_ids - prev_accepted_ids)
        has_e13_in_batch = any(c.get("evidence_tier") in ("E1", "E2", "E3") for c in batch)

        # 版本创建条件（§5.5）：首版必建；后续仅在 state / 采信证据(E1-E3) 变化时新建版本，纯 E4/E5 不建版本
        should_create = False
        if not versions:
            should_create = True
        elif cur_state != prev_state:
            should_create = True
        elif has_e13_in_batch and new_accepted:
            should_create = True

        if not should_create:
            continue

        # 计算 diff_json 三类变更（added / overturned / replaced）
        overturned: list[str] = []
        replaced: list[str] = []
        if cur_state == "denied" and prev_state != "denied":
            overturned = [
                c["claim_id"]
                for c in accumulated
                if c.get("polarity") in ("affirm", "neutral") and c.get("evidence_tier") in ("E3", "E4", "E5")
            ][:5]
        elif cur_state == "corrected" and prev_state != "corrected":
            replaced = [
                c["claim_id"]
                for c in accumulated
                if c.get("polarity") != "correct"
            ][:5]

        trigger = next(
            (c["claim_id"] for c in batch if c.get("evidence_tier") in ("E1", "E2")),
            batch[0]["claim_id"],
        )

        vno = len(versions) + 1
        versions.append(
            {
                "event_id": event_id,
                "version_no": vno,
                "state_before": prev_state,
                "state_after": cur_state,
                "one_liner_before": prev_one_liner,
                "one_liner_after": cur_one_liner,
                "evidence_tier_before": prev_tier,
                "evidence_tier_after": cur_tier,
                "trigger_claim_id": trigger,
                "diff_json": {
                    "added": [c["claim_id"] for c in batch[:5]],
                    "overturned": overturned,
                    "replaced": replaced,
                },
                "actor": "pipeline_s6_v1",
                "day_key": day_key,
            }
        )

        prev_state = cur_state
        prev_tier = cur_tier
        prev_one_liner = cur_one_liner
        prev_accepted_ids = accepted_ids

    return versions


def run_s6_versions(session: Session, *, run_id: str, degraded_reasons: list[str] | None = None) -> dict[str, Any]:
    """执行 S6 状态机重算、版本演化快照生成与 stale 时效判定。"""
    reasons = list(degraded_reasons or [])
    is_degraded = len(reasons) > 0

    stale_cfg = {
        r["event_category"]: int(r["stale_days"])
        for r in session.execute(text("SELECT event_category, stale_days FROM stale_policy_config")).mappings()
    }

    rows = session.execute(
        text(
            """
            SELECT c.claim_id, c.event_id, c.doc_id, c.action_code, c.quote, c.claim_type,
                   c.polarity, c.evidence_tier, c.amount_decimal, c.amount_scope,
                   c.is_inferred_time,
                   d.title AS doc_title, d.cluster_id, d.disclose_time, d.event_time, d.fetch_time,
                   e.canonical_name
            FROM claims c
            JOIN raw_docs d ON d.doc_id = c.doc_id
            LEFT JOIN entities e ON e.entity_id = d.primary_entity_id
            WHERE c.event_id IS NOT NULL
            ORDER BY c.event_id ASC, d.disclose_time ASC NULLS LAST, c.claim_id ASC
            """
        )
    ).mappings().all()

    conflicts_rows = session.execute(
        text("SELECT event_id, status FROM conflicts")
    ).mappings().all()
    open_by_event: dict[str, int] = defaultdict(int)
    resolved_by_event: dict[str, int] = defaultdict(int)
    for cr in conflicts_rows:
        if cr["status"] == "open":
            open_by_event[cr["event_id"]] += 1
        else:
            resolved_by_event[cr["event_id"]] += 1

    # 人工字段锁定优先（§3.3 / 不变量 #4）：同时读取 event 与 claim 级锁定记录
    human_overrides = session.execute(
        text(
            """
            SELECT target_type, target_id, field_name, new_value
            FROM human_overrides
            WHERE locked = TRUE AND target_type IN ('event', 'claim')
            ORDER BY override_id ASC
            """
        )
    ).mappings().all()
    override_by_event: dict[str, dict[str, str]] = defaultdict(dict)
    override_by_claim: dict[str, dict[str, str]] = defaultdict(dict)
    for ho in human_overrides:
        if ho["target_type"] == "event":
            override_by_event[ho["target_id"]][ho["field_name"]] = ho["new_value"]
        elif ho["target_type"] == "claim":
            override_by_claim[ho["target_id"]][ho["field_name"]] = ho["new_value"]

    # 读出已有人工版本记录，重算规则版本后顺延保留（100% 保护人工轨迹）
    existing_human_versions_by_evt: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for hv in session.execute(
        text("SELECT * FROM event_versions WHERE actor NOT LIKE 'pipeline%' ORDER BY event_id, version_no ASC")
    ).mappings():
        existing_human_versions_by_evt[hv["event_id"]].append(dict(hv))

    by_event: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        rd = dict(r)
        cov = override_by_claim.get(rd["claim_id"])
        if cov:
            if "claim_type" in cov:
                rd["claim_type"] = cov["claim_type"]
            if "evidence_tier" in cov:
                rd["evidence_tier"] = cov["evidence_tier"]
            if "polarity" in cov:
                rd["polarity"] = cov["polarity"]
            if "claim_time" in cov:
                try:
                    rd["claim_time"] = datetime.fromisoformat(cov["claim_time"].replace("Z", "+00:00"))
                except ValueError:
                    pass
        rd["has_quant"] = rd["amount_decimal"] is not None
        by_event[rd["event_id"]].append(rd)

    action_title_map = {
        "rumor_clarify": "市场传闻与澄清追踪",
        "correction": "公告及数据更正追踪",
        "contract_framework": "合作框架与合同订单",
        "earnings": "业绩预告与经营披露",
        "capital_op": "股份回购与资本运作",
        "product_tech": "产品发布与技术进展",
        "general": "公司动态与资讯",
    }

    version_inserts: list[dict[str, Any]] = []
    event_updates: list[dict[str, Any]] = []
    skipped_audit_rows: list[dict[str, Any]] = []
    multi_version_events = 0
    stale_events = 0

    for eid, ev_claims in by_event.items():
        ent_name = ev_claims[0]["canonical_name"] or "未识别标的"
        open_cnt = open_by_event[eid]
        res_cnt = resolved_by_event[eid]

        versions = compute_version_history_for_event(
            event_id=eid,
            entity_name=ent_name,
            claims=ev_claims,
            open_conflict_count=open_cnt,
        )
        preserved_human = existing_human_versions_by_evt.get(eid, [])
        if preserved_human:
            base_vno = versions[-1]["version_no"]
            for offset, hv in enumerate(preserved_human, 1):
                versions.append(
                    {
                        "event_id": eid,
                        "version_no": base_vno + offset,
                        "state_before": hv["state_before"],
                        "state_after": hv["state_after"],
                        "one_liner_before": hv["one_liner_before"],
                        "one_liner_after": hv["one_liner_after"],
                        "evidence_tier_before": hv["evidence_tier_before"],
                        "evidence_tier_after": hv["evidence_tier_after"],
                        "trigger_claim_id": hv["trigger_claim_id"],
                        "diff_json": hv["diff_json"] or {"added": [], "overturned": [], "replaced": []},
                        "actor": hv["actor"],
                    }
                )
        if len(versions) >= 2:
            multi_version_events += 1

        latest_v = versions[-1]
        ev_ov = override_by_event[eid]
        final_state = ev_ov.get("state", latest_v["state_after"])
        final_tier = ev_ov.get("evidence_tier", latest_v["evidence_tier_after"])
        final_one_liner = ev_ov.get("one_liner", latest_v["one_liner_after"])

        if ev_ov:
            skipped_audit_rows.append(
                {
                    "run_id": run_id,
                    "eid": eid,
                    "ov": json.dumps(ev_ov, ensure_ascii=False),
                }
            )

        # 计算时间四元组与 stale 覆盖态
        strongest_claims = [c for c in ev_claims if c["evidence_tier"] == final_tier and c["disclose_time"] is not None]
        first_disclose = min((c["disclose_time"] for c in strongest_claims), default=ev_claims[0]["disclose_time"])
        last_disclose = max((c["disclose_time"] for c in ev_claims if c["disclose_time"] is not None), default=first_disclose)
        ev_times = [c["event_time"] for c in ev_claims if c["event_time"] is not None]
        event_time = min(ev_times) if ev_times else None
        fetch_time = max((c["fetch_time"] for c in ev_claims if c["fetch_time"] is not None), default=REFERENCE_NOW_UTC)

        # 判断事件类别对应的 stale_days
        has_framework = any(c["amount_scope"] == "framework" for c in ev_claims)
        has_intent = any(c["amount_scope"] == "intent" for c in ev_claims)
        if has_framework:
            stale_days = stale_cfg.get("framework", 90)
        elif has_intent:
            stale_days = stale_cfg.get("intent", 180)
        else:
            stale_days = stale_cfg.get("general", 30)

        is_stale = False
        if last_disclose is not None and final_state in ("pending", "corroborated", "disputed"):
            if (REFERENCE_NOW_UTC - last_disclose).days > stale_days:
                is_stale = True
                stale_events += 1

        credibility = compute_credibility(ev_claims, open_cnt, res_cnt, is_degraded)
        e1_claims = [c for c in ev_claims if c["evidence_tier"] == "E1"]
        anchor = (e1_claims[0] if e1_claims else ev_claims[0])["claim_id"]

        # 主动作码取出现次数最多（优先 rumor_clarify / correction）
        acts = [classify_action_code(c.get("doc_title") or "", c["quote"]) for c in ev_claims]
        if "rumor_clarify" in acts:
            main_act = "rumor_clarify"
        elif "correction" in acts:
            main_act = "correction"
        else:
            main_act = max(set(acts), key=acts.count)
        title = override_by_event[eid].get("title", f"{ent_name} · {action_title_map.get(main_act, '公司动态与资讯')}")

        event_updates.append(
            {
                "eid": eid,
                "anchor": anchor,
                "title": title,
                "one_liner": final_one_liner,
                "state": final_state,
                "is_stale": is_stale,
                "tier": final_tier,
                "cred": credibility,
                "vno": latest_v["version_no"],
                "deg": is_degraded,
                "reasons": json.dumps(reasons, ensure_ascii=False),
                "fdt": first_disclose.isoformat() if first_disclose else None,
                "edt": event_time.isoformat() if event_time else None,
                "ft": fetch_time.isoformat() if fetch_time else None,
                "lut": (last_disclose or REFERENCE_NOW_UTC).isoformat(),
            }
        )

        for v in versions:
            version_inserts.append(
                {
                    "eid": v["event_id"],
                    "vno": v["version_no"],
                    "sb": v["state_before"],
                    "sa": v["state_after"],
                    "ob": v["one_liner_before"],
                    "oa": v["one_liner_after"],
                    "tb": v["evidence_tier_before"],
                    "ta": v["evidence_tier_after"],
                    "trig": v["trigger_claim_id"],
                    "diff": json.dumps(v["diff_json"], ensure_ascii=False),
                    "actor": v["actor"],
                }
            )

    if event_updates:
        session.execute(
            text(
                """
                UPDATE events AS e
                SET anchor_claim_id = v.anchor,
                    title = v.title,
                    one_liner = v.one_liner,
                    state = v.state,
                    is_stale = v.is_stale,
                    evidence_tier = v.tier,
                    credibility = v.cred,
                    current_version_no = v.vno,
                    degraded = v.deg,
                    degraded_reasons = v.reasons,
                    first_disclose_time = v.fdt,
                    event_time = v.edt,
                    fetch_time = v.ft,
                    last_update_time = v.lut
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(
                    eid TEXT, anchor TEXT, title TEXT, one_liner TEXT,
                    state TEXT, is_stale BOOLEAN, tier TEXT, cred TEXT,
                    vno INTEGER, deg BOOLEAN, reasons JSONB,
                    fdt TIMESTAMPTZ, edt TIMESTAMPTZ, ft TIMESTAMPTZ, lut TIMESTAMPTZ
                )
                WHERE e.event_id = v.eid
                """
            ),
            {"rows_json": json.dumps(event_updates, ensure_ascii=False)},
        )

    session.execute(text("DELETE FROM event_versions"))
    if version_inserts:
        session.execute(
            text(
                """
                INSERT INTO event_versions (
                    event_id, version_no, state_before, state_after,
                    one_liner_before, one_liner_after, evidence_tier_before, evidence_tier_after,
                    trigger_claim_id, diff_json, actor
                )
                SELECT v.eid, v.vno, v.sb, v.sa, v.ob, v.oa, v.tb, v.ta, v.trig, v.diff, v.actor
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(
                    eid TEXT, vno INTEGER, sb TEXT, sa TEXT,
                    ob TEXT, oa TEXT, tb TEXT, ta TEXT,
                    trig TEXT, diff JSONB, actor TEXT
                )
                """
            ),
            {
                "rows_json": json.dumps(
                    [
                        {
                            **vi,
                            "diff": json.loads(vi["diff"]) if isinstance(vi["diff"], str) else vi["diff"],
                        }
                        for vi in version_inserts
                    ],
                    ensure_ascii=False,
                )
            },
        )

    if skipped_audit_rows:
        session.execute(
            text(
                """
                INSERT INTO audit_log (run_id, actor, action, target_type, target_id, output_json)
                VALUES (:run_id, 's6_guard', 'skipped_due_to_human', 'event', :eid, CAST(:ov AS jsonb))
                """
            ),
            skipped_audit_rows,
        )

    return {
        "status": "ok",
        "events_updated": len(event_updates),
        "versions_built": len(version_inserts),
        "multi_version_events": multi_version_events,
        "stale_events": stale_events,
    }
