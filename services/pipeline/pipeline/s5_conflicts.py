"""S5 冲突检测与复核阶段（规则候选 + LLM conflict_confirm 复核）。"""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from llm.client import confirm_conflict_with_llm

_TIER_RANK = {"E1": 1, "E2": 2, "E3": 3, "E4": 4, "E5": 5}


def _detect_rule_candidates(event_id: str, claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """在同一事件内按规则检测属性级冲突候选。"""
    candidates: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()

    # 1. 存在性/极性对立（affirm/neutral 传闻或报道 vs E1/E2 deny 澄清）
    denies = [c for c in claims if c.get("polarity") == "deny" and c.get("evidence_tier") in ("E1", "E2", "E3")]
    affirms = [c for c in claims if c.get("polarity") in ("affirm", "neutral") and c.get("claim_id") not in {d["claim_id"] for d in denies}]
    # 优先选传闻/框架/早期报道作为被推翻左侧，最强 E1/E2 澄清作为右侧
    if denies and affirms:
        best_deny = min(denies, key=lambda c: _TIER_RANK.get(c["evidence_tier"], 9))
        target_left = max(
            affirms,
            key=lambda c: (
                1 if c.get("claim_type") == "rumor" else 0,
                _TIER_RANK.get(c["evidence_tier"], 1),
            ),
        )
        if target_left["claim_id"] != best_deny["claim_id"]:
            candidates.append(
                {
                    "left": target_left,
                    "right": best_deny,
                    "attribute": "existence",
                }
            )
            seen_pairs.add((target_left["claim_id"], best_deny["claim_id"]))

    # 2. 同口径金额数值差异（不同口径不比较、不判冲突）
    by_scope: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in claims:
        if c.get("amount_decimal") is not None and c.get("amount_scope") != "unknown":
            by_scope[c["amount_scope"]].append(c)

    for scope, items in by_scope.items():
        if len(items) < 2:
            continue
        items_sorted = sorted(items, key=lambda x: str(x.get("disclose_time") or ""))
        left = items_sorted[0]
        right = items_sorted[-1]
        v1 = float(left["amount_decimal"])
        v2 = float(right["amount_decimal"])
        if v1 > 0 and abs(v2 - v1) / v1 > 0.20 and (left["claim_id"], right["claim_id"]) not in seen_pairs:
            candidates.append(
                {
                    "left": left,
                    "right": right,
                    "attribute": "amount",
                }
            )
            seen_pairs.add((left["claim_id"], right["claim_id"]))

    return candidates[:2]


def run_s5_conflicts(
    session: Session,
    *,
    run_id: str,
    fault_profile: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """执行 S5 冲突检测与 LLM 复核，写入 conflicts 表。"""
    rows = session.execute(
        text(
            """
            SELECT c.claim_id, c.event_id, c.doc_id, c.quote, c.claim_type, c.polarity,
                   c.evidence_tier, c.amount_decimal, c.amount_raw, c.amount_scope,
                   d.publisher, d.title AS doc_title, d.disclose_time
            FROM claims c
            JOIN raw_docs d ON d.doc_id = c.doc_id
            WHERE c.event_id IS NOT NULL
            ORDER BY c.event_id ASC, d.disclose_time ASC NULLS LAST, c.claim_id ASC
            """
        )
    ).mappings().all()

    by_event: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_event[r["event_id"]].append(dict(r))

    all_candidates: list[tuple[str, dict[str, Any]]] = []
    for eid, ev_claims in by_event.items():
        for cand in _detect_rule_candidates(eid, ev_claims):
            all_candidates.append((eid, cand))

    existing_cache = {
        r["cache_key"]: r["output_json"]
        for r in session.execute(
            text("SELECT cache_key, output_json FROM llm_cache WHERE task = 'conflict_confirm'")
        ).mappings()
    }

    new_cache_rows: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []
    conflict_inserts: list[dict[str, Any]] = []
    llm_degraded = False

    def _fmt_claim(c: dict[str, Any]) -> str:
        return f"[{c['evidence_tier']}/{c['claim_type']}/{c['polarity']}] 发布方:{c['publisher']} | 标题:{c['doc_title']} | 引文:{c['quote']}"

    results_list: list[tuple[str, dict[str, Any], Any]] = []
    if use_llm and all_candidates:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {
                pool.submit(
                    confirm_conflict_with_llm,
                    left_claim_text=_fmt_claim(cand["left"]),
                    right_claim_text=_fmt_claim(cand["right"]),
                    cached_outputs=existing_cache,
                    fault_profile=fault_profile,
                ): (eid, cand)
                for eid, cand in all_candidates[:40]
            }
            for fut in as_completed(futs):
                eid, cand = futs[fut]
                results_list.append((eid, cand, fut.result()))
    else:
        for eid, cand in all_candidates:
            results_list.append((eid, cand, None))

    for idx, (eid, cand, res) in enumerate(results_list, 1):
        left = cand["left"]
        right = cand["right"]
        attr = cand["attribute"]
        cid = f"cnf_{eid}_{idx:02d}"

        if res is None:
            # 纯规则模式：若存在 E1/E2 对立，按等级采信并标待复核
            lt = _TIER_RANK.get(left["evidence_tier"], 9)
            rt = _TIER_RANK.get(right["evidence_tier"], 9)
            if rt < lt and right["evidence_tier"] in ("E1", "E2"):
                status = "resolved"
                adopted_id = right["claim_id"]
                reason = f"规则按证据等级采信 {right['evidence_tier']} 澄清/更正（未运行 LLM 复核）"
            else:
                status = "open"
                adopted_id = None
                reason = "规则检测到潜在属性冲突，待复核"
            conflict_inserts.append(
                {
                    "cid": cid,
                    "eid": eid,
                    "lcid": left["claim_id"],
                    "rcid": right["claim_id"],
                    "attr": attr,
                    "status": status,
                    "nr": True,
                    "ac": adopted_id,
                    "reason": reason,
                }
            )
            continue

        if res.degraded or res.output_json is None:
            llm_degraded = True
            conflict_inserts.append(
                {
                    "cid": cid,
                    "eid": eid,
                    "lcid": left["claim_id"],
                    "rcid": right["claim_id"],
                    "attr": attr,
                    "status": "open",
                    "nr": True,
                    "ac": None,
                    "reason": f"LLM复核不可用({res.error_code})，保留规则候选待复核",
                }
            )
            audit_rows.append(
                {
                    "run_id": run_id,
                    "actor": "llm",
                    "action": "conflict_confirm_failed",
                    "target_type": "event",
                    "target_id": eid,
                    "prompt_id": res.task,
                    "prompt_version": res.prompt_version,
                    "model": res.model,
                    "input_digest": res.input_hash,
                    "input_excerpt": res.input_excerpt,
                    "output_json": json.dumps({"error_code": res.error_code}, ensure_ascii=False),
                    "confidence": None,
                    "latency_ms": res.latency_ms,
                    "tokens_in": res.tokens_in,
                    "tokens_out": res.tokens_out,
                }
            )
            continue

        out = res.output_json
        if not res.from_cache:
            new_cache_rows.append(
                {
                    "k": res.cache_key,
                    "task": res.task,
                    "pv": res.prompt_version,
                    "m": res.model,
                    "ih": res.input_hash,
                    "oj": json.dumps(out, ensure_ascii=False),
                    "ti": res.tokens_in,
                    "to": res.tokens_out,
                }
            )
        audit_rows.append(
            {
                "run_id": run_id,
                "actor": "llm_cache" if res.from_cache else "llm",
                "action": "conflict_confirm",
                "target_type": "event",
                "target_id": eid,
                "prompt_id": res.task,
                "prompt_version": res.prompt_version,
                "model": res.model,
                "input_digest": res.input_hash,
                "input_excerpt": res.input_excerpt,
                "output_json": json.dumps(out, ensure_ascii=False),
                "confidence": 0.9 if out["is_conflict"] else 0.7,
                "latency_ms": res.latency_ms,
                "tokens_in": res.tokens_in,
                "tokens_out": res.tokens_out,
            }
        )

        if not out["is_conflict"]:
            continue

        side = out["adopted_side"]
        # 若双方同属 E1/E2 且不存在明显等级压制，或 LLM 未采信任一方，保留 open
        lt = _TIER_RANK.get(left["evidence_tier"], 9)
        rt = _TIER_RANK.get(right["evidence_tier"], 9)
        if side == "right" and (rt < lt or right["evidence_tier"] in ("E1", "E2")):
            status = "resolved"
            adopted_id = right["claim_id"]
        elif side == "left" and lt < rt:
            status = "resolved"
            adopted_id = left["claim_id"]
        else:
            status = "open"
            adopted_id = None

        conflict_inserts.append(
            {
                "cid": cid,
                "eid": eid,
                "lcid": left["claim_id"],
                "rcid": right["claim_id"],
                "attr": out["attribute"],
                "status": status,
                "nr": status == "open",
                "ac": adopted_id,
                "reason": out["reason"],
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

    session.execute(text("DELETE FROM conflicts"))
    if conflict_inserts:
        session.execute(
            text(
                """
                INSERT INTO conflicts (
                    conflict_id, event_id, left_claim_id, right_claim_id,
                    attribute, status, needs_review, adopted_claim_id, resolution_reason,
                    resolved_at
                ) VALUES (
                    :cid, :eid, :lcid, :rcid,
                    :attr, :status, :nr, :ac, :reason,
                    CASE WHEN :status = 'resolved' THEN NOW() ELSE NULL END
                )
                """
            ),
            conflict_inserts,
        )

    return {
        "status": "degraded" if llm_degraded else "ok",
        "candidates_detected": len(all_candidates),
        "conflicts_saved": len(conflict_inserts),
        "open_conflicts": sum(1 for x in conflict_inserts if x["status"] == "open"),
        "resolved_conflicts": sum(1 for x in conflict_inserts if x["status"] == "resolved"),
        "llm_degraded": llm_degraded,
    }
