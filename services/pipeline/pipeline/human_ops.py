"""人工操作闭环服务与单事件局部重建（Batch 3）。

严格遵守不变量 #4（人工优先）与 #2（数据可追溯/审计只追加）：
- 任何人工合并、拆分、标为无关、字段修正与实体消歧均写入 merge_decisions / human_overrides / audit_log；
- 绝不对 audit_log 执行 UPDATE 或 DELETE（append-only 触发器硬保护）；
- 每次人工操作仅局部重算受影响事件的 assertion_groups、事件版本与 event_read_model，保证响应速度。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
import json
from typing import Any
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from pipeline.rule_builder import _compute_market_window_from_cache
from pipeline.s4_merge import build_assertion_groups_for_event
from pipeline.s6_versions import REFERENCE_NOW_UTC, compute_version_history_for_event
from rules.clustering import best_tier, build_rule_one_liner, classify_action_code, compute_credibility

VALID_REASON_CODES = {
    "false_merge",
    "missed_merge",
    "wrong_type",
    "wrong_tier",
    "wrong_span",
    "hallucinated_amount",
    "wrong_time",
    "other",
}

_TIER_RANK = {"E1": 1, "E2": 2, "E3": 3, "E4": 4, "E5": 5}


def _validate_reason_code(reason_code: str) -> str:
    rc = (reason_code or "other").strip()
    if rc not in VALID_REASON_CODES:
        raise ValueError(f"非法人工修正原因码: {rc}")
    return rc


def _group_amounts_by_scope(claims: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    for c in claims:
        if not c.get("amount_raw"):
            continue
        scope = c.get("amount_scope") or "unknown"
        key = (scope, c["amount_raw"])
        if key in seen:
            continue
        seen.add(key)
        grouped[scope].append(
            {
                "claim_id": c["claim_id"],
                "doc_id": c["doc_id"],
                "evidence_tier": c["evidence_tier"],
                "amount_raw": c["amount_raw"],
                "amount_decimal": str(c["amount_decimal"]) if c.get("amount_decimal") is not None else None,
                "amount_unit": c.get("amount_unit") or "CNY",
                "amount_scope": scope,
            }
        )
    return dict(grouped)


def _insert_human_override(
    session: Session,
    *,
    target_type: str,
    target_id: str,
    field_name: str,
    old_value: str | None,
    new_value: str,
    reason_code: str,
    note: str,
    actor: str,
) -> int:
    row = session.execute(
        text(
            """
            INSERT INTO human_overrides (
                target_type, target_id, field_name, old_value, new_value,
                reason_code, note, actor, locked
            ) VALUES (
                :tt, :tid, :fn, :ov, :nv, :rc, :note, :actor, TRUE
            )
            RETURNING override_id
            """
        ),
        {
            "tt": target_type,
            "tid": target_id,
            "fn": field_name,
            "ov": old_value,
            "nv": new_value,
            "rc": reason_code,
            "note": note,
            "actor": actor,
        },
    ).first()
    return int(row[0])


def _insert_audit_log(
    session: Session,
    *,
    run_id: str,
    actor: str,
    action: str,
    target_type: str,
    target_id: str,
    input_excerpt: str,
    output_json: dict[str, Any],
    overridden_by: int | None = None,
) -> None:
    session.execute(
        text(
            """
            INSERT INTO audit_log (
                run_id, actor, action, target_type, target_id,
                input_excerpt, output_json, confidence, overridden_by
            ) VALUES (
                :rid, :actor, :act, :tt, :tid,
                :inp, CAST(:out AS jsonb), 1.0, :ob
            )
            """
        ),
        {
            "rid": run_id,
            "actor": actor,
            "act": action,
            "tt": target_type,
            "tid": target_id,
            "inp": input_excerpt[:300],
            "out": json.dumps(output_json, ensure_ascii=False),
            "ob": overridden_by,
        },
    )


def fetch_event_human_overrides(session: Session, event_id: str, claim_ids: list[str]) -> list[dict[str, Any]]:
    """查询某事件及其下全部 claims 的人工锁定记录。"""
    rows = session.execute(
        text(
            """
            SELECT override_id, target_type, target_id, field_name, old_value, new_value,
                   reason_code, note, actor, locked, created_at
            FROM human_overrides
            WHERE locked = TRUE
              AND (
                (target_type = 'event' AND target_id = :eid)
                OR (target_type = 'claim' AND target_id = ANY(:cids))
              )
            ORDER BY created_at DESC, override_id DESC
            """
        ),
        {"eid": event_id, "cids": claim_ids or ["__none__"]},
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        if d.get("created_at"):
            d["created_at"] = d["created_at"].isoformat()
        out.append(d)
    return out


def fetch_event_unresolved_mentions(session: Session, doc_ids: list[str]) -> list[dict[str, Any]]:
    """查询关联文档的实体消歧记录。"""
    if not doc_ids:
        return []
    rows = session.execute(
        text(
            """
            SELECT m.mention_id, m.doc_id, m.raw_mention, m.candidate_entity_ids,
                   m.resolved_entity_id, m.status, m.resolved_by, m.resolved_at,
                   d.title AS doc_title
            FROM entity_mentions m
            JOIN raw_docs d ON d.doc_id = m.doc_id
            WHERE m.doc_id = ANY(:dids)
            ORDER BY m.mention_id ASC
            """
        ),
        {"dids": doc_ids},
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        if d.get("resolved_at"):
            d["resolved_at"] = d["resolved_at"].isoformat()
        out.append(d)
    return out


def rebuild_single_event_and_read_model(
    session: Session,
    *,
    event_id: str,
    run_id: str,
    preserve_human_versions: bool = True,
) -> dict[str, Any]:
    """局部重建单事件的 assertion_groups、事件指标与 event_read_model。"""
    ev_row = session.execute(
        text(
            """
            SELECT e.*, ent.canonical_name, ent.thscode, ent.subsector
            FROM events e
            LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
            WHERE e.event_id = :eid
            """
        ),
        {"eid": event_id},
    ).mappings().first()
    if not ev_row:
        raise ValueError(f"未找到事件 {event_id}")

    ev = dict(ev_row)
    claim_rows = session.execute(
        text(
            """
            SELECT c.*, d.source_channel, d.publisher, d.title AS doc_title,
                   d.cluster_id, d.disclose_time, d.event_time, d.fetch_time
            FROM claims c
            JOIN raw_docs d ON d.doc_id = c.doc_id
            WHERE c.event_id = :eid
            ORDER BY CASE c.evidence_tier WHEN 'E1' THEN 1 WHEN 'E2' THEN 2 WHEN 'E3' THEN 3 WHEN 'E4' THEN 4 ELSE 5 END,
                     d.disclose_time ASC NULLS LAST,
                     c.claim_id ASC
            """
        ),
        {"eid": event_id},
    ).mappings().all()
    ev_claims = [dict(r) for r in claim_rows]
    for c in ev_claims:
        c["has_quant"] = c.get("amount_decimal") is not None

    if not ev_claims:
        return {"event_id": event_id, "claims_count": 0, "rebuilt": False}

    # 重建该事件 assertion_groups
    session.execute(text("DELETE FROM assertion_groups WHERE event_id = :eid"), {"eid": event_id})
    ags = build_assertion_groups_for_event(event_id, ev_claims)
    for ag in ags:
        session.execute(
            text(
                """
                INSERT INTO assertion_groups (
                    group_id, event_id, fingerprint, polarity, canonical_statement,
                    independent_cluster_count, best_tier, is_corroborated
                ) VALUES (
                    :gid, :eid, :fp, :pol, :stmt, :cnt, :tier, :corr
                )
                """
            ),
            {
                "gid": ag["group_id"],
                "eid": ag["event_id"],
                "fp": ag["fingerprint"],
                "pol": ag["polarity"],
                "stmt": ag["canonical_statement"],
                "cnt": ag["independent_cluster_count"],
                "tier": ag["best_tier"],
                "corr": ag["is_corroborated"],
            },
        )
        for cid in ag["claim_ids"]:
            session.execute(
                text("UPDATE claims SET assertion_group_id = :gid WHERE claim_id = :cid"),
                {"gid": ag["group_id"], "cid": cid},
            )

    conflicts_rows = session.execute(
        text("SELECT * FROM conflicts WHERE event_id = :eid ORDER BY conflict_id ASC"),
        {"eid": event_id},
    ).mappings().all()
    conflicts = []
    open_cnt = 0
    resolved_cnt = 0
    for cfr in conflicts_rows:
        cd = dict(cfr)
        if cd["status"] == "open":
            open_cnt += 1
        else:
            resolved_cnt += 1
        if cd.get("created_at"):
            cd["created_at"] = cd["created_at"].isoformat()
        if cd.get("resolved_at"):
            cd["resolved_at"] = cd["resolved_at"].isoformat()
        conflicts.append(cd)

    claim_ids = [c["claim_id"] for c in ev_claims]
    doc_ids = list(dict.fromkeys(c["doc_id"] for c in ev_claims))
    overrides = fetch_event_human_overrides(session, event_id, claim_ids)
    event_override_map = {
        o["field_name"]: o["new_value"]
        for o in reversed(overrides)
        if o["target_type"] == "event"
    }

    ent_name = ev.get("canonical_name") or "未识别标的"
    rule_versions = compute_version_history_for_event(
        event_id=event_id,
        entity_name=ent_name,
        claims=ev_claims,
        open_conflict_count=open_cnt,
    )
    latest_rule_v = rule_versions[-1]

    existing_versions = session.execute(
        text("SELECT * FROM event_versions WHERE event_id = :eid ORDER BY version_no ASC"),
        {"eid": event_id},
    ).mappings().all()
    human_versions = [
        dict(v) for v in existing_versions if not str(v.get("actor") or "").startswith("pipeline")
    ]

    if preserve_human_versions and not existing_versions:
        for rv in rule_versions:
            session.execute(
                text(
                    """
                    INSERT INTO event_versions (
                        event_id, version_no, state_before, state_after,
                        one_liner_before, one_liner_after, evidence_tier_before, evidence_tier_after,
                        trigger_claim_id, diff_json, actor
                    ) VALUES (
                        :eid, :vno, :sb, :sa, :ob, :oa, :tb, :ta, :trig, CAST(:diff AS jsonb), :actor
                    )
                    """
                ),
                {
                    "eid": event_id,
                    "vno": rv["version_no"],
                    "sb": rv["state_before"],
                    "sa": rv["state_after"],
                    "ob": rv["one_liner_before"],
                    "oa": rv["one_liner_after"],
                    "tb": rv["evidence_tier_before"],
                    "ta": rv["evidence_tier_after"],
                    "trig": rv["trigger_claim_id"],
                    "diff": json.dumps(rv["diff_json"], ensure_ascii=False),
                    "actor": rv["actor"],
                },
            )
    elif not preserve_human_versions:
        # 仅保留规则与既有人工版本列表一致顺序
        pass

    final_versions_rows = session.execute(
        text("SELECT * FROM event_versions WHERE event_id = :eid ORDER BY version_no ASC"),
        {"eid": event_id},
    ).mappings().all()
    final_versions: list[dict[str, Any]] = []
    for vr in final_versions_rows:
        vd = dict(vr)
        if vd.get("created_at"):
            vd["created_at"] = vd["created_at"].isoformat()
        final_versions.append(vd)

    final_state = event_override_map.get("state", latest_rule_v["state_after"])
    final_tier = event_override_map.get("evidence_tier", latest_rule_v["evidence_tier_after"])
    final_title = event_override_map.get("title", ev["title"])
    final_one_liner = event_override_map.get("one_liner") or ev["one_liner"]
    if not final_one_liner or final_one_liner == "构建中...":
        final_one_liner = latest_rule_v["one_liner_after"]

    max_vno = max([int(v["version_no"]) for v in final_versions], default=int(ev["current_version_no"]))
    if human_versions and max_vno == 0:
        max_vno = len(human_versions)

    strongest = [c for c in ev_claims if c["evidence_tier"] == final_tier and c.get("disclose_time") is not None]
    first_disclose = min((c["disclose_time"] for c in strongest), default=ev_claims[0].get("disclose_time"))
    last_disclose = max((c["disclose_time"] for c in ev_claims if c.get("disclose_time") is not None), default=first_disclose)
    ev_times = [c["event_time"] for c in ev_claims if c.get("event_time") is not None]
    event_time = min(ev_times) if ev_times else ev.get("event_time")
    fetch_time = max((c["fetch_time"] for c in ev_claims if c.get("fetch_time") is not None), default=REFERENCE_NOW_UTC)

    credibility = compute_credibility(ev_claims, open_cnt, resolved_cnt, bool(ev.get("degraded")))
    e1_claims = [c for c in ev_claims if c["evidence_tier"] == "E1"]
    anchor = (e1_claims[0] if e1_claims else ev_claims[0])["claim_id"]

    session.execute(
        text(
            """
            UPDATE events
            SET anchor_claim_id = :anchor,
                title = :title,
                one_liner = :ol,
                state = :st,
                evidence_tier = :tier,
                credibility = :cred,
                current_version_no = :vno,
                first_disclose_time = :fdt,
                event_time = :edt,
                fetch_time = :ft,
                last_update_time = GREATEST(last_update_time, NOW())
            WHERE event_id = :eid
            """
        ),
        {
            "anchor": anchor,
            "title": final_title,
            "ol": final_one_liner,
            "st": final_state,
            "tier": final_tier,
            "cred": credibility,
            "vno": max_vno,
            "fdt": first_disclose,
            "edt": event_time,
            "ft": fetch_time,
            "eid": event_id,
        },
    )

    sorted_claims = sorted(
        ev_claims,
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

    bars = []
    if ev.get("thscode"):
        snap_rows = session.execute(
            text("SELECT thscode, trade_date, close_price, volume FROM market_snapshots WHERE thscode = :tc ORDER BY trade_date"),
            {"tc": ev["thscode"]},
        ).mappings().all()
        bars = [dict(r) for r in snap_rows]

    bars_by_code = {ev["thscode"]: bars} if ev.get("thscode") else {}
    independent_clusters = {c.get("cluster_id") for c in ev_claims if c.get("cluster_id")}
    unresolved_mentions = fetch_event_unresolved_mentions(session, doc_ids)

    existing_rm = session.execute(
        text("SELECT payload_json FROM event_read_model WHERE event_id = :eid"),
        {"eid": event_id},
    ).scalar()
    prev_unknowns = (existing_rm or {}).get("unknowns", []) if isinstance(existing_rm, dict) else []

    payload = {
        "event_id": event_id,
        "title": final_title,
        "one_liner": final_one_liner,
        "state": final_state,
        "is_stale": bool(ev.get("is_stale")),
        "evidence_tier": final_tier,
        "credibility": credibility,
        "current_version_no": max_vno,
        "degraded": bool(ev.get("degraded")),
        "degraded_reasons": list(ev.get("degraded_reasons") or []),
        "has_valid_evidence": any(c["evidence_tier"] in ("E1", "E2", "E3") for c in ev_claims),
        "entity": {
            "entity_id": ev.get("primary_entity_id"),
            "canonical_name": ev.get("canonical_name"),
            "thscode": ev.get("thscode"),
            "subsector": ev.get("subsector"),
        },
        "time_quad": {
            "event_time": event_time.isoformat() if event_time else None,
            "disclose_time": first_disclose.isoformat() if first_disclose else None,
            "fetch_time": fetch_time.isoformat() if fetch_time else None,
            "update_time": datetime.now(UTC).isoformat(),
            "is_inferred_time": any(bool(c.get("is_inferred_time")) for c in ev_claims),
        },
        "source_breakdown": dict(Counter(c["source_channel"] for c in ev_claims)),
        "tier_breakdown": dict(Counter(c["evidence_tier"] for c in ev_claims)),
        "facts": facts,
        "inferences": inferences,
        "unknowns": prev_unknowns,
        "versions": final_versions,
        "conflicts": conflicts,
        "assertion_groups": [
            {
                "group_id": ag["group_id"],
                "event_id": ag["event_id"],
                "fingerprint": ag["fingerprint"],
                "polarity": ag["polarity"],
                "canonical_statement": ag["canonical_statement"],
                "independent_cluster_count": ag["independent_cluster_count"],
                "best_tier": ag["best_tier"],
                "is_corroborated": ag["is_corroborated"],
            }
            for ag in ags
        ],
        "amount_groups_by_scope": _group_amounts_by_scope(ev_claims),
        "market_window": _compute_market_window_from_cache(bars_by_code, ev.get("thscode"), first_disclose),
        "human_overrides": overrides,
        "unresolved_mentions": unresolved_mentions,
        "independent_cluster_count": max(1, len(independent_clusters)) if ev_claims else 0,
        "total_doc_count": len(doc_ids),
        "built_at": datetime.now(UTC).isoformat(),
        "source_version_no": max_vno,
    }

    session.execute(
        text(
            """
            INSERT INTO event_read_model (event_id, source_version_no, payload_json, degraded, built_at)
            VALUES (:eid, :vno, CAST(:payload AS jsonb), :deg, NOW())
            ON CONFLICT (event_id) DO UPDATE SET
                source_version_no = EXCLUDED.source_version_no,
                payload_json = EXCLUDED.payload_json,
                degraded = EXCLUDED.degraded,
                built_at = NOW()
            """
        ),
        {
            "eid": event_id,
            "vno": max_vno,
            "payload": json.dumps(payload, ensure_ascii=False),
            "deg": bool(ev.get("degraded")),
        },
    )

    return {
        "event_id": event_id,
        "version_no": max_vno,
        "state": final_state,
        "overrides_count": len(overrides),
        "rebuilt": True,
    }


def _append_human_version(
    session: Session,
    *,
    event_id: str,
    state_before: str,
    state_after: str,
    one_liner_before: str,
    one_liner_after: str,
    tier_before: str,
    tier_after: str,
    trigger_claim_id: str | None,
    diff_json: dict[str, Any],
    actor: str,
) -> int:
    max_vno = int(
        session.execute(
            text("SELECT COALESCE(MAX(version_no), 0) FROM event_versions WHERE event_id = :eid"),
            {"eid": event_id},
        ).scalar()
        or 0
    )
    new_vno = max_vno + 1
    session.execute(
        text(
            """
            INSERT INTO event_versions (
                event_id, version_no, state_before, state_after,
                one_liner_before, one_liner_after, evidence_tier_before, evidence_tier_after,
                trigger_claim_id, diff_json, actor
            ) VALUES (
                :eid, :vno, :sb, :sa, :ob, :oa, :tb, :ta, :trig, CAST(:diff AS jsonb), :actor
            )
            """
        ),
        {
            "eid": event_id,
            "vno": new_vno,
            "sb": state_before,
            "sa": state_after,
            "ob": one_liner_before,
            "oa": one_liner_after,
            "tb": tier_before,
            "ta": tier_after,
            "trig": trigger_claim_id,
            "diff": json.dumps(diff_json, ensure_ascii=False),
            "actor": actor,
        },
    )
    return new_vno


def human_merge_into_event(
    session: Session,
    *,
    target_event_id: str,
    claim_ids: list[str] | None = None,
    source_event_id: str | None = None,
    reason_code: str = "missed_merge",
    note: str = "",
    actor: str = "demo-admin",
) -> dict[str, Any]:
    """人工合并指定 claim 或源事件到目标事件，写入 actor='human' 决策实现重跑保护。"""
    rc = _validate_reason_code(reason_code)
    target_ev = session.execute(
        text("SELECT * FROM events WHERE event_id = :eid"),
        {"eid": target_event_id},
    ).mappings().first()
    if not target_ev:
        raise ValueError(f"目标事件不存在: {target_event_id}")

    incoming_cids: list[str] = list(claim_ids or [])
    if source_event_id:
        if source_event_id == target_event_id:
            raise ValueError("源事件与目标事件不能相同")
        src_rows = session.execute(
            text("SELECT claim_id FROM claims WHERE event_id = :eid"),
            {"eid": source_event_id},
        ).scalars().all()
        incoming_cids.extend(list(src_rows))

    incoming_cids = list(dict.fromkeys(incoming_cids))
    if not incoming_cids:
        raise ValueError("未指定待合并的断言或源事件")

    target_anchor = target_ev.get("anchor_claim_id")
    if not target_anchor:
        target_anchor = session.execute(
            text("SELECT claim_id FROM claims WHERE event_id = :eid LIMIT 1"),
            {"eid": target_event_id},
        ).scalar()

    old_event_ids: set[str] = set()
    for cid in incoming_cids:
        prev_eid = session.execute(text("SELECT event_id FROM claims WHERE claim_id = :cid"), {"cid": cid}).scalar()
        if prev_eid and prev_eid != target_event_id:
            old_event_ids.add(prev_eid)

        if target_anchor and target_anchor != cid:
            lcid, rcid = (min(target_anchor, cid), max(target_anchor, cid))
            session.execute(
                text(
                    """
                    INSERT INTO merge_decisions (
                        left_claim_id, right_claim_id, target_event_id, decision, actor, confidence, reason
                    ) VALUES (
                        :lcid, :rcid, :teid, 'merge', 'human', 1.0, :reason
                    )
                    """
                ),
                {"lcid": lcid, "rcid": rcid, "teid": target_event_id, "reason": note or f"人工合并({rc})"},
            )

        session.execute(
            text(
                """
                INSERT INTO event_members (claim_id, event_id, source)
                VALUES (:cid, :eid, 'human')
                ON CONFLICT (claim_id) DO UPDATE SET event_id = EXCLUDED.event_id, source = 'human'
                """
            ),
            {"cid": cid, "eid": target_event_id},
        )
        session.execute(
            text("UPDATE claims SET event_id = :eid WHERE claim_id = :cid"),
            {"eid": target_event_id, "cid": cid},
        )

    # 也将目标事件既有成员标记保留或锚点固化
    override_id = _insert_human_override(
        session,
        target_type="event",
        target_id=target_event_id,
        field_name="merge_member",
        old_value=source_event_id or ",".join(sorted(old_event_ids)) or None,
        new_value=",".join(incoming_cids),
        reason_code=rc,
        note=note or f"人工合入 {len(incoming_cids)} 条断言",
        actor=actor,
    )
    run_id = f"human_merge_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    _insert_audit_log(
        session,
        run_id=run_id,
        actor=actor,
        action="human_merge",
        target_type="event",
        target_id=target_event_id,
        input_excerpt=f"source_event={source_event_id}, claims={incoming_cids}",
        output_json={"merged_claims": incoming_cids, "reason_code": rc, "note": note},
        overridden_by=override_id,
    )

    _append_human_version(
        session,
        event_id=target_event_id,
        state_before=target_ev["state"],
        state_after=target_ev["state"],
        one_liner_before=target_ev["one_liner"],
        one_liner_after=target_ev["one_liner"],
        tier_before=target_ev["evidence_tier"],
        tier_after=target_ev["evidence_tier"],
        trigger_claim_id=incoming_cids[0],
        diff_json={"added": incoming_cids, "overturned": [], "replaced": []},
        actor=f"human:{actor}",
    )

    # 清理已空的旧源事件，若尚有剩余则重建其读模型
    for old_eid in old_event_ids:
        rem = int(session.execute(text("SELECT COUNT(*) FROM claims WHERE event_id = :eid"), {"eid": old_eid}).scalar() or 0)
        if rem == 0:
            session.execute(text("DELETE FROM events WHERE event_id = :eid"), {"eid": old_eid})
        else:
            rebuild_single_event_and_read_model(session, event_id=old_eid, run_id=run_id)

    rebuilt = rebuild_single_event_and_read_model(session, event_id=target_event_id, run_id=run_id)
    return {"ok": True, "override_id": override_id, "target_event_id": target_event_id, "merged_claims": incoming_cids, **rebuilt}


def human_split_from_event(
    session: Session,
    *,
    source_event_id: str,
    claim_ids: list[str],
    mark_unrelated: bool = False,
    new_title: str | None = None,
    reason_code: str = "false_merge",
    note: str = "",
    actor: str = "demo-admin",
) -> dict[str, Any]:
    """从事件中人工拆分出指定断言（可标为 unrelated），并写入 merge_decisions(actor='human') 防止重跑复并。"""
    rc = _validate_reason_code(reason_code)
    src_ev = session.execute(
        text("SELECT e.*, ent.canonical_name FROM events e LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id WHERE e.event_id = :eid"),
        {"eid": source_event_id},
    ).mappings().first()
    if not src_ev:
        raise ValueError(f"源事件不存在: {source_event_id}")

    src_claims = session.execute(
        text(
            """
            SELECT c.*, d.title AS doc_title, d.primary_entity_id
            FROM claims c JOIN raw_docs d ON d.doc_id = c.doc_id
            WHERE c.event_id = :eid
            """
        ),
        {"eid": source_event_id},
    ).mappings().all()
    src_claim_map = {c["claim_id"]: dict(c) for c in src_claims}

    split_cids = [cid for cid in dict.fromkeys(claim_ids) if cid in src_claim_map]
    if not split_cids:
        raise ValueError("未在原事件中找到待拆分断言")
    remaining_cids = [cid for cid in src_claim_map if cid not in split_cids]
    if not remaining_cids:
        raise ValueError("至少需保留 1 条断言在原事件中，不可整事件拆空")

    new_event_id = f"evt_human_split_{uuid.uuid4().hex[:8]}"
    first_split_cl = src_claim_map[split_cids[0]]
    ent_id = first_split_cl.get("primary_entity_id") or src_ev.get("primary_entity_id")
    ent_name = src_ev.get("canonical_name") or first_split_cl.get("subject") or "人工拆分事件"
    act_code = classify_action_code(first_split_cl.get("doc_title") or "", first_split_cl["quote"])
    init_state = "denied" if (first_split_cl["polarity"] == "deny" and first_split_cl["evidence_tier"] in ("E1", "E2")) else (
        "confirmed" if (first_split_cl["evidence_tier"] == "E1" and first_split_cl.get("amount_decimal") is not None) else "pending"
    )
    fallback_title = f"{ent_name} · 人工拆分独立档案" if not mark_unrelated else f"{ent_name} · 人工标为无关事件"
    final_new_title = (new_title or "").strip() or fallback_title
    init_one_liner = build_rule_one_liner(ent_name, act_code, init_state, [first_split_cl])

    session.execute(
        text(
            """
            INSERT INTO events (
                event_id, primary_entity_id, anchor_claim_id, title, one_liner,
                state, evidence_tier, credibility, current_version_no
            ) VALUES (
                :eid, :peid, :anchor, :title, :ol, :st, :tier, 'medium', 1
            )
            """
        ),
        {
            "eid": new_event_id,
            "peid": ent_id,
            "anchor": split_cids[0],
            "title": final_new_title,
            "ol": init_one_liner,
            "st": init_state,
            "tier": first_split_cl["evidence_tier"],
        },
    )

    decision_label = "unrelated" if mark_unrelated else "split"
    keep_anchor = remaining_cids[0]
    for cid in split_cids:
        lcid, rcid = (min(keep_anchor, cid), max(keep_anchor, cid))
        session.execute(
            text(
                """
                INSERT INTO merge_decisions (
                    left_claim_id, right_claim_id, target_event_id, decision, actor, confidence, reason
                ) VALUES (
                    :lcid, :rcid, :teid, :dec, 'human', 1.0, :reason
                )
                """
            ),
            {
                "lcid": lcid,
                "rcid": rcid,
                "teid": new_event_id,
                "dec": decision_label,
                "reason": note or f"人工{decision_label}({rc})",
            },
        )
        session.execute(
            text(
                """
                INSERT INTO event_members (claim_id, event_id, source)
                VALUES (:cid, :eid, 'human')
                ON CONFLICT (claim_id) DO UPDATE SET event_id = EXCLUDED.event_id, source = 'human'
                """
            ),
            {"cid": cid, "eid": new_event_id},
        )
        session.execute(
            text("UPDATE claims SET event_id = :eid WHERE claim_id = :cid"),
            {"eid": new_event_id, "cid": cid},
        )

    override_id = _insert_human_override(
        session,
        target_type="event",
        target_id=source_event_id,
        field_name="split_member",
        old_value=",".join(split_cids),
        new_value=new_event_id,
        reason_code=rc,
        note=note or f"人工拆出至 {new_event_id} ({decision_label})",
        actor=actor,
    )
    run_id = f"human_split_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    _insert_audit_log(
        session,
        run_id=run_id,
        actor=actor,
        action=f"human_{decision_label}",
        target_type="event",
        target_id=source_event_id,
        input_excerpt=f"split_claims={split_cids}",
        output_json={"new_event_id": new_event_id, "decision": decision_label, "reason_code": rc, "note": note},
        overridden_by=override_id,
    )

    _append_human_version(
        session,
        event_id=source_event_id,
        state_before=src_ev["state"],
        state_after=src_ev["state"],
        one_liner_before=src_ev["one_liner"],
        one_liner_after=src_ev["one_liner"],
        tier_before=src_ev["evidence_tier"],
        tier_after=src_ev["evidence_tier"],
        trigger_claim_id=keep_anchor,
        diff_json={"added": [], "overturned": [], "replaced": split_cids},
        actor=f"human:{actor}",
    )

    rebuild_single_event_and_read_model(session, event_id=source_event_id, run_id=run_id)
    new_rm = rebuild_single_event_and_read_model(session, event_id=new_event_id, run_id=run_id)
    return {
        "ok": True,
        "override_id": override_id,
        "source_event_id": source_event_id,
        "new_event_id": new_event_id,
        "split_claims": split_cids,
        "decision": decision_label,
        "new_event": new_rm,
    }


def human_override_claim(
    session: Session,
    *,
    claim_id: str,
    claim_type: str | None = None,
    evidence_tier: str | None = None,
    polarity: str | None = None,
    claim_time: str | None = None,
    reason_code: str = "wrong_type",
    note: str = "",
    actor: str = "demo-admin",
) -> dict[str, Any]:
    """人工修正单条断言字段（类型/等级/极性/时间）并锁定保护。"""
    rc = _validate_reason_code(reason_code)
    cl = session.execute(text("SELECT * FROM claims WHERE claim_id = :cid"), {"cid": claim_id}).mappings().first()
    if not cl:
        raise ValueError(f"未找到断言: {claim_id}")

    updates: dict[str, Any] = {}
    override_ids: list[int] = []

    if claim_type and claim_type in ("fact", "opinion", "inference", "rumor") and claim_type != cl["claim_type"]:
        oid = _insert_human_override(
            session,
            target_type="claim",
            target_id=claim_id,
            field_name="claim_type",
            old_value=cl["claim_type"],
            new_value=claim_type,
            reason_code=rc,
            note=note,
            actor=actor,
        )
        override_ids.append(oid)
        updates["claim_type"] = claim_type

    if evidence_tier and evidence_tier in ("E1", "E2", "E3", "E4", "E5") and evidence_tier != cl["evidence_tier"]:
        oid = _insert_human_override(
            session,
            target_type="claim",
            target_id=claim_id,
            field_name="evidence_tier",
            old_value=cl["evidence_tier"],
            new_value=evidence_tier,
            reason_code=rc,
            note=note,
            actor=actor,
        )
        override_ids.append(oid)
        updates["evidence_tier"] = evidence_tier

    if polarity and polarity in ("affirm", "deny", "correct", "neutral") and polarity != cl["polarity"]:
        oid = _insert_human_override(
            session,
            target_type="claim",
            target_id=claim_id,
            field_name="polarity",
            old_value=cl["polarity"],
            new_value=polarity,
            reason_code=rc,
            note=note,
            actor=actor,
        )
        override_ids.append(oid)
        updates["polarity"] = polarity

    if claim_time is not None and claim_time.strip():
        parsed_dt = datetime.fromisoformat(claim_time.strip().replace("Z", "+00:00"))
        old_dt_str = cl["claim_time"].isoformat() if cl.get("claim_time") else None
        if parsed_dt.isoformat() != old_dt_str:
            oid = _insert_human_override(
                session,
                target_type="claim",
                target_id=claim_id,
                field_name="claim_time",
                old_value=old_dt_str,
                new_value=parsed_dt.isoformat(),
                reason_code=rc,
                note=note,
                actor=actor,
            )
            override_ids.append(oid)
            updates["claim_time"] = parsed_dt

    if not updates and note.strip():
        oid = _insert_human_override(
            session,
            target_type="claim",
            target_id=claim_id,
            field_name="human_note",
            old_value=None,
            new_value=note.strip(),
            reason_code=rc,
            note=note.strip(),
            actor=actor,
        )
        override_ids.append(oid)

    if not override_ids:
        raise ValueError("未检测到有效修改字段或备注")

    if updates:
        set_clauses = ", ".join(f"{k} = :{k}" for k in updates)
        params = {**updates, "cid": claim_id}
        session.execute(text(f"UPDATE claims SET {set_clauses} WHERE claim_id = :cid"), params)

    run_id = f"human_claim_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    _insert_audit_log(
        session,
        run_id=run_id,
        actor=actor,
        action="human_override_claim",
        target_type="claim",
        target_id=claim_id,
        input_excerpt=cl["quote"][:200],
        output_json={"updates": {k: str(v) for k, v in updates.items()}, "reason_code": rc, "note": note},
        overridden_by=override_ids[0],
    )

    event_id = cl.get("event_id")
    rebuilt: dict[str, Any] = {}
    if event_id:
        ev = session.execute(text("SELECT * FROM events WHERE event_id = :eid"), {"eid": event_id}).mappings().first()
        if ev:
            _append_human_version(
                session,
                event_id=event_id,
                state_before=ev["state"],
                state_after=ev["state"],
                one_liner_before=ev["one_liner"],
                one_liner_after=ev["one_liner"],
                tier_before=ev["evidence_tier"],
                tier_after=ev["evidence_tier"],
                trigger_claim_id=claim_id,
                diff_json={"added": [], "overturned": [], "replaced": [claim_id]},
                actor=f"human:{actor}",
            )
            rebuilt = rebuild_single_event_and_read_model(session, event_id=event_id, run_id=run_id)

    return {"ok": True, "claim_id": claim_id, "override_ids": override_ids, "event_id": event_id, **rebuilt}


def human_override_event(
    session: Session,
    *,
    event_id: str,
    one_liner: str | None = None,
    state: str | None = None,
    evidence_tier: str | None = None,
    title: str | None = None,
    reason_code: str = "other",
    note: str = "",
    actor: str = "demo-admin",
) -> dict[str, Any]:
    """人工修正事件级结论/状态/等级/标题并锁定，保证重跑不覆盖。"""
    rc = _validate_reason_code(reason_code)
    ev = session.execute(text("SELECT * FROM events WHERE event_id = :eid"), {"eid": event_id}).mappings().first()
    if not ev:
        raise ValueError(f"未找到事件: {event_id}")

    override_ids: list[int] = []
    next_vals: dict[str, str] = {}

    candidates = [
        ("one_liner", one_liner, None),
        ("state", state, {"pending", "corroborated", "confirmed", "corrected", "denied", "disputed"}),
        ("evidence_tier", evidence_tier, {"E1", "E2", "E3", "E4", "E5"}),
        ("title", title, None),
    ]
    for fname, raw_val, allowed in candidates:
        if raw_val is None:
            continue
        val = raw_val.strip()
        if not val or val == ev.get(fname):
            continue
        if allowed and val not in allowed:
            raise ValueError(f"非法 {fname}: {val}")
        oid = _insert_human_override(
            session,
            target_type="event",
            target_id=event_id,
            field_name=fname,
            old_value=str(ev.get(fname) or ""),
            new_value=val,
            reason_code=rc,
            note=note,
            actor=actor,
        )
        override_ids.append(oid)
        next_vals[fname] = val

    if not override_ids and note.strip():
        oid = _insert_human_override(
            session,
            target_type="event",
            target_id=event_id,
            field_name="human_note",
            old_value=None,
            new_value=note.strip(),
            reason_code=rc,
            note=note.strip(),
            actor=actor,
        )
        override_ids.append(oid)

    if not override_ids:
        raise ValueError("未检测到有效变更内容")

    if next_vals:
        set_sql = ", ".join(f"{k} = :{k}" for k in next_vals)
        session.execute(text(f"UPDATE events SET {set_sql} WHERE event_id = :eid"), {**next_vals, "eid": event_id})

    _append_human_version(
        session,
        event_id=event_id,
        state_before=ev["state"],
        state_after=next_vals.get("state", ev["state"]),
        one_liner_before=ev["one_liner"],
        one_liner_after=next_vals.get("one_liner", ev["one_liner"]),
        tier_before=ev["evidence_tier"],
        tier_after=next_vals.get("evidence_tier", ev["evidence_tier"]),
        trigger_claim_id=ev.get("anchor_claim_id"),
        diff_json={"added": [], "overturned": [], "replaced": []},
        actor=f"human:{actor}",
    )

    run_id = f"human_event_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    _insert_audit_log(
        session,
        run_id=run_id,
        actor=actor,
        action="human_override_event",
        target_type="event",
        target_id=event_id,
        input_excerpt=ev["one_liner"][:200],
        output_json={"updates": next_vals, "reason_code": rc, "note": note},
        overridden_by=override_ids[0],
    )

    rebuilt = rebuild_single_event_and_read_model(session, event_id=event_id, run_id=run_id)
    return {"ok": True, "event_id": event_id, "override_ids": override_ids, **rebuilt}


def human_resolve_entity_mention(
    session: Session,
    *,
    mention_id: int,
    selected_candidate: str | None = None,
    resolved_entity_id: str | None = None,
    status: str = "resolved",
    note: str = "",
    actor: str = "demo-admin",
) -> dict[str, Any]:
    """人工确认歧义实体候选或标为无关，更新 entity_mentions 并写入审计与锁定记录。"""
    if status not in ("resolved", "ignored"):
        raise ValueError(f"非法消歧状态: {status}")

    mention = session.execute(
        text("SELECT * FROM entity_mentions WHERE mention_id = :mid"),
        {"mid": mention_id},
    ).mappings().first()
    if not mention:
        raise ValueError(f"未找到消歧记录 mention_id={mention_id}")

    final_entity_id = resolved_entity_id
    if not final_entity_id and selected_candidate and status == "resolved":
        # 尝试从候选字符串中提取代码或名称匹配 entities 表
        entities = session.execute(text("SELECT entity_id, canonical_name, thscode FROM entities")).mappings().all()
        for ent in entities:
            if (ent["thscode"] and ent["thscode"] in selected_candidate) or ent["canonical_name"] in selected_candidate:
                final_entity_id = ent["entity_id"]
                break

    session.execute(
        text(
            """
            UPDATE entity_mentions
            SET resolved_entity_id = :reid,
                status = :st,
                resolved_by = :actor,
                resolved_at = NOW()
            WHERE mention_id = :mid
            """
        ),
        {"reid": final_entity_id, "st": status, "actor": actor, "mid": mention_id},
    )

    nv = selected_candidate or final_entity_id or status
    oid = _insert_human_override(
        session,
        target_type="entity_mention",
        target_id=str(mention_id),
        field_name="resolved_entity",
        old_value=mention["status"],
        new_value=nv,
        reason_code="other",
        note=note or f"实体简称「{mention['raw_mention']}」人工消歧 -> {nv}",
        actor=actor,
    )

    run_id = f"human_disamb_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    _insert_audit_log(
        session,
        run_id=run_id,
        actor=actor,
        action="entity_resolve",
        target_type="entity_mention",
        target_id=str(mention_id),
        input_excerpt=f"doc_id={mention['doc_id']}, raw_mention={mention['raw_mention']}",
        output_json={
            "status": status,
            "selected_candidate": selected_candidate,
            "resolved_entity_id": final_entity_id,
            "note": note,
        },
        overridden_by=oid,
    )

    # 若关联文档已进入某个事件，顺便刷新该事件读模型
    linked_eids = session.execute(
        text("SELECT DISTINCT event_id FROM claims WHERE doc_id = :did AND event_id IS NOT NULL"),
        {"did": mention["doc_id"]},
    ).scalars().all()
    for eid in linked_eids:
        rebuild_single_event_and_read_model(session, event_id=eid, run_id=run_id)

    return {
        "ok": True,
        "mention_id": mention_id,
        "status": status,
        "selected_candidate": selected_candidate,
        "resolved_entity_id": final_entity_id,
        "override_id": oid,
    }
