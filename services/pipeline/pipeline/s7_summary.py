"""S7 结论合成、数字后置校验、合规检查与全量 event_read_model 重建阶段。"""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from llm.client import synthesize_summary_with_llm
from pipeline.rule_builder import _compute_market_window_from_cache
from rules.compliance import check_compliance, verify_summary_numbers

_TIER_RANK = {"E1": 1, "E2": 2, "E3": 3, "E4": 4, "E5": 5}
INSUFFICIENT_FALLBACK_TEXT = "数据不足，暂不合成结论"


def _group_amounts_by_scope(claims: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """按 amount_scope 分组整理金额条目（不同口径不相加、并列展示）。"""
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


def run_s7_summary_and_read_model(
    session: Session,
    *,
    run_id: str,
    fault_profile: str | None = None,
    use_llm: bool = True,
    base_degraded_reasons: list[str] | None = None,
) -> dict[str, Any]:
    """对多文档核心事件执行 LLM 结论合成 + 数字/合规后置校验，并重建全部读模型。"""
    global_reasons = list(base_degraded_reasons or [])

    events = session.execute(
        text(
            """
            SELECT e.*, ent.canonical_name, ent.thscode, ent.subsector
            FROM events e
            LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
            ORDER BY e.last_update_time DESC
            """
        )
    ).mappings().all()

    claim_rows = session.execute(
        text(
            """
            SELECT c.*, d.source_channel, d.publisher, d.title AS doc_title,
                   d.cluster_id, d.disclose_time, d.event_time, d.fetch_time
            FROM claims c
            JOIN raw_docs d ON d.doc_id = c.doc_id
            WHERE c.event_id IS NOT NULL
            ORDER BY c.event_id, CASE c.evidence_tier WHEN 'E1' THEN 1 WHEN 'E2' THEN 2 WHEN 'E3' THEN 3 WHEN 'E4' THEN 4 ELSE 5 END, d.disclose_time ASC NULLS LAST
            """
        )
    ).mappings().all()

    version_rows = session.execute(
        text("SELECT * FROM event_versions ORDER BY event_id, version_no ASC")
    ).mappings().all()
    conflict_rows = session.execute(
        text("SELECT * FROM conflicts ORDER BY event_id, conflict_id ASC")
    ).mappings().all()
    ag_rows = session.execute(
        text("SELECT * FROM assertion_groups ORDER BY event_id, group_id ASC")
    ).mappings().all()
    snap_rows = session.execute(
        text("SELECT thscode, trade_date, close_price, volume FROM market_snapshots ORDER BY thscode, trade_date")
    ).mappings().all()

    claims_by_evt: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cr in claim_rows:
        claims_by_evt[cr["event_id"]].append(dict(cr))
    versions_by_evt: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for vr in version_rows:
        vd = dict(vr)
        if vd.get("created_at"):
            vd["created_at"] = vd["created_at"].isoformat()
        versions_by_evt[vr["event_id"]].append(vd)
    conflicts_by_evt: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cfr in conflict_rows:
        cd = dict(cfr)
        if cd.get("created_at"):
            cd["created_at"] = cd["created_at"].isoformat()
        if cd.get("resolved_at"):
            cd["resolved_at"] = cd["resolved_at"].isoformat()
        conflicts_by_evt[cfr["event_id"]].append(cd)
    ags_by_evt: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for agr in ag_rows:
        ad = dict(agr)
        if ad.get("created_at"):
            ad["created_at"] = ad["created_at"].isoformat()
        ags_by_evt[agr["event_id"]].append(ad)
    bars_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sr in snap_rows:
        bars_by_code[sr["thscode"]].append(dict(sr))

    existing_cache = {
        r["cache_key"]: r["output_json"]
        for r in session.execute(
            text("SELECT cache_key, output_json FROM llm_cache WHERE task = 'summary'")
        ).mappings()
    }

    # 读取人工锁定覆盖记录与实体消歧记录（人工结果优先保护）
    override_rows = session.execute(
        text(
            """
            SELECT override_id, target_type, target_id, field_name, old_value, new_value,
                   reason_code, note, actor, locked, created_at
            FROM human_overrides
            WHERE locked = TRUE
            ORDER BY created_at DESC, override_id DESC
            """
        )
    ).mappings().all()
    overrides_by_target: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    locked_event_one_liners: dict[str, str] = {}
    for orow in override_rows:
        od = dict(orow)
        if od.get("created_at"):
            od["created_at"] = od["created_at"].isoformat()
        overrides_by_target[(od["target_type"], od["target_id"])].append(od)
        if od["target_type"] == "event" and od["field_name"] == "one_liner" and od["target_id"] not in locked_event_one_liners:
            locked_event_one_liners[od["target_id"]] = od["new_value"]

    mention_rows = session.execute(
        text(
            """
            SELECT m.mention_id, m.doc_id, m.raw_mention, m.candidate_entity_ids,
                   m.resolved_entity_id, m.status, m.resolved_by, m.resolved_at,
                   d.title AS doc_title
            FROM entity_mentions m
            JOIN raw_docs d ON d.doc_id = m.doc_id
            ORDER BY m.mention_id ASC
            """
        )
    ).mappings().all()
    mentions_by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for mr in mention_rows:
        md = dict(mr)
        if md.get("resolved_at"):
            md["resolved_at"] = md["resolved_at"].isoformat()
        mentions_by_doc[md["doc_id"]].append(md)

    # 选择重点多文档事件调用 LLM 结论合成（含 ≥3 条断言的事件，上限 25 个；跳过已被人工锁定 one_liner 的事件）
    llm_target_events = [
        dict(ev)
        for ev in events
        if len(claims_by_evt.get(ev["event_id"], [])) >= 3 and ev["event_id"] not in locked_event_one_liners
    ][:25]

    def _build_event_ctx(ev: dict[str, Any], ev_claims: list[dict[str, Any]]) -> str:
        lines = [
            f"事件标题：{ev['title']}",
            f"标的：{ev.get('canonical_name')} ({ev.get('thscode')})",
            f"当前状态：{ev['state']} | 最高等级：{ev['evidence_tier']}",
            "已抽取核心断言列表（含等级/极性/口径/引文）：",
        ]
        for c in ev_claims[:12]:
            lines.append(
                f"- [{c['evidence_tier']}/{c['claim_type']}/{c['polarity']}/scope={c['amount_scope']}] {c['quote'][:160]}"
            )
        return "\n".join(lines)

    llm_outputs: dict[str, Any] = {}
    if use_llm and llm_target_events:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {
                pool.submit(
                    synthesize_summary_with_llm,
                    event_context=_build_event_ctx(ev, claims_by_evt[ev["event_id"]]),
                    cached_outputs=existing_cache,
                    fault_profile=fault_profile,
                ): ev["event_id"]
                for ev in llm_target_events
            }
            for fut in as_completed(futs):
                eid = futs[fut]
                llm_outputs[eid] = fut.result()

    new_cache_rows: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []
    event_one_liner_updates: list[dict[str, Any]] = []
    rm_rows: list[dict[str, Any]] = []

    llm_degraded_count = 0
    num_check_failures = 0
    compliance_failures = 0

    for ev_raw in events:
        ev = dict(ev_raw)
        eid = ev["event_id"]
        ev_claims = claims_by_evt.get(eid, [])
        ev_reasons = list(global_reasons)
        ev_degraded = bool(ev.get("degraded")) or len(ev_reasons) > 0

        source_quotes = [c["quote"] for c in ev_claims] + [c.get("doc_title", "") for c in ev_claims]
        llm_res = llm_outputs.get(eid)

        # 默认规则分栏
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
        unknowns: list[str] = []
        one_liner = ev["one_liner"]
        if eid in locked_event_one_liners:
            one_liner = locked_event_one_liners[eid]
            audit_rows.append(
                {
                    "run_id": run_id,
                    "actor": "s7_guard",
                    "action": "skipped_due_to_human",
                    "target_type": "event",
                    "target_id": eid,
                    "prompt_id": None,
                    "prompt_version": None,
                    "model": None,
                    "input_digest": None,
                    "input_excerpt": one_liner[:200],
                    "output_json": json.dumps({"preserved_field": "one_liner", "value": one_liner}, ensure_ascii=False),
                    "confidence": 1.0,
                    "latency_ms": 0,
                    "tokens_in": 0,
                    "tokens_out": 0,
                }
            )

        if llm_res is not None:
            if llm_res.degraded or llm_res.output_json is None:
                llm_degraded_count += 1
                ev_degraded = True
                ev_reasons.append(f"summary:{llm_res.error_code}")
                audit_rows.append(
                    {
                        "run_id": run_id,
                        "actor": "llm",
                        "action": "summary_failed",
                        "target_type": "event",
                        "target_id": eid,
                        "prompt_id": llm_res.task,
                        "prompt_version": llm_res.prompt_version,
                        "model": llm_res.model,
                        "input_digest": llm_res.input_hash,
                        "input_excerpt": llm_res.input_excerpt,
                        "output_json": json.dumps({"error_code": llm_res.error_code}, ensure_ascii=False),
                        "confidence": None,
                        "latency_ms": llm_res.latency_ms,
                        "tokens_in": llm_res.tokens_in,
                        "tokens_out": llm_res.tokens_out,
                    }
                )
            else:
                out = llm_res.output_json
                if not llm_res.from_cache:
                    new_cache_rows.append(
                        {
                            "k": llm_res.cache_key,
                            "task": llm_res.task,
                            "pv": llm_res.prompt_version,
                            "m": llm_res.model,
                            "ih": llm_res.input_hash,
                            "oj": json.dumps(out, ensure_ascii=False),
                            "ti": llm_res.tokens_in,
                            "to": llm_res.tokens_out,
                        }
                    )

                candidate_text = "\n".join([out["one_liner"], *out.get("facts", []), *out.get("inferences", [])])
                num_ok, bad_nums = verify_summary_numbers(candidate_text, source_quotes)
                comp_ok, bad_terms = check_compliance(candidate_text)

                if not num_ok:
                    num_check_failures += 1
                    ev_degraded = True
                    ev_reasons.append("summary:NUMBER_CHECK_FAILED")
                    one_liner = INSUFFICIENT_FALLBACK_TEXT
                    audit_rows.append(
                        {
                            "run_id": run_id,
                            "actor": "number_guard",
                            "action": "summary_rejected",
                            "target_type": "event",
                            "target_id": eid,
                            "prompt_id": llm_res.task,
                            "prompt_version": llm_res.prompt_version,
                            "model": llm_res.model,
                            "input_digest": llm_res.input_hash,
                            "input_excerpt": llm_res.input_excerpt,
                            "output_json": json.dumps({"code": "NUMBER_CHECK_FAILED", "unverified": bad_nums}, ensure_ascii=False),
                            "confidence": None,
                            "latency_ms": llm_res.latency_ms,
                            "tokens_in": llm_res.tokens_in,
                            "tokens_out": llm_res.tokens_out,
                        }
                    )
                elif not comp_ok:
                    compliance_failures += 1
                    ev_degraded = True
                    ev_reasons.append("summary:COMPLIANCE_BLOCKED")
                    audit_rows.append(
                        {
                            "run_id": run_id,
                            "actor": "compliance_guard",
                            "action": "summary_rejected",
                            "target_type": "event",
                            "target_id": eid,
                            "prompt_id": llm_res.task,
                            "prompt_version": llm_res.prompt_version,
                            "model": llm_res.model,
                            "input_digest": llm_res.input_hash,
                            "input_excerpt": llm_res.input_excerpt,
                            "output_json": json.dumps({"code": "COMPLIANCE_BLOCKED", "terms": bad_terms}, ensure_ascii=False),
                            "confidence": None,
                            "latency_ms": llm_res.latency_ms,
                            "tokens_in": llm_res.tokens_in,
                            "tokens_out": llm_res.tokens_out,
                        }
                    )
                else:
                    one_liner = out["one_liner"]
                    unknowns = list(out.get("unknowns") or [])
                    # 把 LLM 合成的事实句绑定到最匹配的源 claim_id 以保持可点击溯源
                    if out.get("facts") and sorted_claims:
                        fact_claims = [c for c in sorted_claims if c["claim_type"] == "fact"] or sorted_claims
                        facts = [
                            {
                                "text": f"[{fact_claims[min(i, len(fact_claims) - 1)]['evidence_tier']}] {ft}",
                                "claim_id": fact_claims[min(i, len(fact_claims) - 1)]["claim_id"],
                                "doc_id": fact_claims[min(i, len(fact_claims) - 1)]["doc_id"],
                                "evidence_tier": fact_claims[min(i, len(fact_claims) - 1)]["evidence_tier"],
                            }
                            for i, ft in enumerate(out["facts"])
                        ]
                    if out.get("inferences") and sorted_claims:
                        inf_claims = [c for c in sorted_claims if c["claim_type"] != "fact"] or sorted_claims
                        inferences = [
                            {
                                "text": f"[{inf_claims[min(i, len(inf_claims) - 1)]['evidence_tier']}/推断] {it}",
                                "claim_id": inf_claims[min(i, len(inf_claims) - 1)]["claim_id"],
                                "doc_id": inf_claims[min(i, len(inf_claims) - 1)]["doc_id"],
                                "evidence_tier": inf_claims[min(i, len(inf_claims) - 1)]["evidence_tier"],
                            }
                            for i, it in enumerate(out["inferences"])
                        ]

                    audit_rows.append(
                        {
                            "run_id": run_id,
                            "actor": "llm_cache" if llm_res.from_cache else "llm",
                            "action": "summary",
                            "target_type": "event",
                            "target_id": eid,
                            "prompt_id": llm_res.task,
                            "prompt_version": llm_res.prompt_version,
                            "model": llm_res.model,
                            "input_digest": llm_res.input_hash,
                            "input_excerpt": llm_res.input_excerpt,
                            "output_json": json.dumps(out, ensure_ascii=False),
                            "confidence": 0.9,
                            "latency_ms": llm_res.latency_ms,
                            "tokens_in": llm_res.tokens_in,
                            "tokens_out": llm_res.tokens_out,
                        }
                    )

        event_one_liner_updates.append(
            {
                "eid": eid,
                "one_liner": one_liner,
                "deg": ev_degraded,
                "reasons": list(dict.fromkeys(ev_reasons)),
            }
        )

        has_e13 = any(c["evidence_tier"] in ("E1", "E2", "E3") for c in ev_claims)
        ev_doc_ids = list(dict.fromkeys(c["doc_id"] for c in ev_claims))
        ev_clusters = {c.get("cluster_id") for c in ev_claims if c.get("cluster_id")}
        ev_overrides = list(overrides_by_target.get(("event", eid), []))
        for c in ev_claims:
            ev_overrides.extend(overrides_by_target.get(("claim", c["claim_id"]), []))
        ev_overrides.sort(key=lambda x: int(x.get("override_id") or 0), reverse=True)
        ev_mentions = [m for did in ev_doc_ids for m in mentions_by_doc.get(did, [])]

        payload = {
            "event_id": eid,
            "title": ev["title"],
            "one_liner": one_liner,
            "state": ev["state"],
            "is_stale": bool(ev["is_stale"]),
            "evidence_tier": ev["evidence_tier"],
            "credibility": ev["credibility"],
            "current_version_no": int(ev["current_version_no"]),
            "degraded": ev_degraded,
            "degraded_reasons": list(dict.fromkeys(ev_reasons)),
            "has_valid_evidence": has_e13,
            "entity": {
                "entity_id": ev.get("primary_entity_id"),
                "canonical_name": ev.get("canonical_name"),
                "thscode": ev.get("thscode"),
                "subsector": ev.get("subsector"),
            },
            "time_quad": {
                "event_time": ev["event_time"].isoformat() if ev.get("event_time") else None,
                "disclose_time": ev["first_disclose_time"].isoformat() if ev.get("first_disclose_time") else None,
                "fetch_time": ev["fetch_time"].isoformat() if ev.get("fetch_time") else None,
                "update_time": ev["last_update_time"].isoformat() if ev.get("last_update_time") else None,
                "is_inferred_time": any(bool(c.get("is_inferred_time")) for c in ev_claims),
            },
            "source_breakdown": dict(Counter(c["source_channel"] for c in ev_claims)),
            "tier_breakdown": dict(Counter(c["evidence_tier"] for c in ev_claims)),
            "facts": facts,
            "inferences": inferences,
            "unknowns": unknowns,
            "versions": versions_by_evt.get(eid, []),
            "conflicts": conflicts_by_evt.get(eid, []),
            "assertion_groups": ags_by_evt.get(eid, []),
            "amount_groups_by_scope": _group_amounts_by_scope(ev_claims),
            "market_window": _compute_market_window_from_cache(
                bars_by_code, ev.get("thscode"), ev.get("first_disclose_time")
            ),
            "human_overrides": ev_overrides,
            "unresolved_mentions": ev_mentions,
            "independent_cluster_count": max(1, len(ev_clusters)) if ev_claims else 0,
            "total_doc_count": len(ev_doc_ids),
            "built_at": datetime.now(UTC).isoformat(),
            "source_version_no": int(ev["current_version_no"]),
        }
        rm_rows.append(
            {
                "eid": eid,
                "vno": int(ev["current_version_no"]),
                "payload": json.dumps(payload, ensure_ascii=False),
                "deg": ev_degraded,
            }
        )

    if new_cache_rows:
        session.execute(
            text(
                """
                INSERT INTO llm_cache (cache_key, task, prompt_version, model, input_hash, output_json, tokens_in, tokens_out)
                VALUES (:k, :task, :pv, :m, :ih, CAST(:oj AS jsonb), :ti, :to)
                ON CONFLICT (cache_key) DO NOTHING
                """
            ),
            new_cache_rows,
        )

    if audit_rows:
        session.execute(
            text(
                """
                INSERT INTO audit_log (
                    run_id, actor, action, target_type, target_id,
                    prompt_id, prompt_version, model, input_digest, input_excerpt,
                    output_json, confidence, latency_ms, tokens_in, tokens_out
                ) VALUES (
                    :run_id, :actor, :action, :target_type, :target_id,
                    :prompt_id, :prompt_version, :model, :input_digest, :input_excerpt,
                    CAST(:output_json AS jsonb), :confidence, :latency_ms, :tokens_in, :tokens_out
                )
                """
            ),
            audit_rows,
        )

    if event_one_liner_updates:
        session.execute(
            text(
                """
                UPDATE events AS e
                SET one_liner = v.one_liner,
                    degraded = v.deg,
                    degraded_reasons = v.reasons
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(
                    eid TEXT, one_liner TEXT, deg BOOLEAN, reasons JSONB
                )
                WHERE e.event_id = v.eid
                """
            ),
            {"rows_json": json.dumps(event_one_liner_updates, ensure_ascii=False)},
        )

    session.execute(text("DELETE FROM event_read_model"))
    if rm_rows:
        session.execute(
            text(
                """
                INSERT INTO event_read_model (event_id, source_version_no, payload_json, degraded, built_at)
                SELECT v.eid, v.vno, v.payload, v.deg, NOW()
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(
                    eid TEXT, vno INTEGER, payload JSONB, deg BOOLEAN
                )
                """
            ),
            {
                "rows_json": json.dumps(
                    [
                        {
                            "eid": r["eid"],
                            "vno": r["vno"],
                            "payload": json.loads(r["payload"]),
                            "deg": r["deg"],
                        }
                        for r in rm_rows
                    ],
                    ensure_ascii=False,
                )
            },
        )

    return {
        "status": "degraded" if (llm_degraded_count > 0 or num_check_failures > 0) else "ok",
        "events_summarized": len(llm_target_events),
        "read_models_rebuilt": len(rm_rows),
        "llm_degraded_count": llm_degraded_count,
        "number_check_failures": num_check_failures,
        "compliance_failures": compliance_failures,
    }
