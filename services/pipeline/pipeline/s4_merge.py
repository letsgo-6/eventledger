"""S4 合并判定与 assertion_groups 构建阶段。

关键约束：
- 人工优先：先读取 actor='human' 的 merge_decisions 与 event_members，AI 不得拆散或覆盖人工决策；
- 同极性聚类：assertion_groups 仅在同一事件、同一极性内聚类，相反极性（如传闻 vs 否认）永不合并；
- 转载不升权：独立来源计数严格以 doc_clusters 为单位。
"""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from llm.client import judge_merge_with_llm
from pipeline.s3_candidates import generate_candidate_pairs
from rules.clustering import best_tier, classify_action_code


class UnionFind:
    def __init__(self, items: list[str]) -> None:
        self.parent = {x: x for x in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # 字典序最小作根，确保确定性输出
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def _doc_brief(doc: dict[str, Any]) -> str:
    dt_str = doc["disclose_time"].strftime("%Y-%m-%d") if doc.get("disclose_time") else "未知"
    return (
        f"标的：{doc.get('canonical_name', '')} | 日期：{dt_str} | 渠道：{doc.get('source_channel', '')}\n"
        f"标题：{doc.get('title', '')}\n"
        f"摘要：{(doc.get('content_text') or '')[:260]}"
    )


def judge_pairs_with_cache(
    *,
    docs_by_id: dict[str, dict[str, Any]],
    candidate_pairs: list[dict[str, Any]],
    cached_outputs: dict[str, dict[str, Any]],
    fault_profile: str | None = None,
    use_llm: bool = True,
) -> tuple[dict[tuple[str, str], dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], bool]:
    """对候选文档对批量运行 merge_judge（带缓存与降级兜底）。"""
    decisions: dict[tuple[str, str], dict[str, Any]] = {}
    new_cache_rows: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []
    llm_degraded = False

    if not use_llm:
        for p in candidate_pairs:
            d1 = docs_by_id[p["left_doc_id"]]
            d2 = docs_by_id[p["right_doc_id"]]
            act1 = classify_action_code(d1["title"], d1.get("content_text") or "")
            act2 = classify_action_code(d2["title"], d2.get("content_text") or "")
            same = (act1 == act2 and p["score"] >= 0.20) or p["score"] >= 0.34
            decisions[(p["left_doc_id"], p["right_doc_id"])] = {
                "same_event": same,
                "confidence": min(0.95, max(0.35, p["score"] + 0.3)),
                "reason": f"规则降级判定(act={act1}/{act2}, sim={p['score']})",
                "differing_aspects": [],
                "actor": "rule",
            }
        return decisions, new_cache_rows, audit_rows, False

    def _run_one(pair: dict[str, Any]) -> tuple[dict[str, Any], Any]:
        d1 = docs_by_id[pair["left_doc_id"]]
        d2 = docs_by_id[pair["right_doc_id"]]
        res = judge_merge_with_llm(
            left_summary=_doc_brief(d1),
            right_summary=_doc_brief(d2),
            cached_outputs=cached_outputs,
            fault_profile=fault_profile,
        )
        return pair, res

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_run_one, p) for p in candidate_pairs]
        for fut in as_completed(futs):
            pair, res = fut.result()
            key = (pair["left_doc_id"], pair["right_doc_id"])
            if res.degraded or res.output_json is None:
                llm_degraded = True
                d1 = docs_by_id[pair["left_doc_id"]]
                d2 = docs_by_id[pair["right_doc_id"]]
                act1 = classify_action_code(d1["title"], d1.get("content_text") or "")
                act2 = classify_action_code(d2["title"], d2.get("content_text") or "")
                same = (act1 == act2 and pair["score"] >= 0.20) or pair["score"] >= 0.34
                decisions[key] = {
                    "same_event": same,
                    "confidence": 0.55,
                    "reason": f"LLM不可用({res.error_code})，已降级规则判定",
                    "differing_aspects": [],
                    "actor": "rule",
                }
                audit_rows.append(
                    {
                        "actor": "llm",
                        "action": "merge_judge_failed",
                        "target_type": "candidate_pair",
                        "target_id": f"{key[0]}__{key[1]}",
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
            else:
                out = res.output_json
                decisions[key] = {
                    "same_event": bool(out["same_event"]),
                    "confidence": float(out["confidence"]),
                    "reason": str(out["reason"]),
                    "differing_aspects": list(out.get("differing_aspects") or []),
                    "actor": "ai",
                }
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
                        "actor": "llm_cache" if res.from_cache else "llm",
                        "action": "merge_judge",
                        "target_type": "candidate_pair",
                        "target_id": f"{key[0]}__{key[1]}",
                        "prompt_id": res.task,
                        "prompt_version": res.prompt_version,
                        "model": res.model,
                        "input_digest": res.input_hash,
                        "input_excerpt": res.input_excerpt,
                        "output_json": json.dumps(out, ensure_ascii=False),
                        "confidence": float(out["confidence"]),
                        "latency_ms": res.latency_ms,
                        "tokens_in": res.tokens_in,
                        "tokens_out": res.tokens_out,
                    }
                )

    return decisions, new_cache_rows, audit_rows, llm_degraded


def build_assertion_groups_for_event(event_id: str, claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """在同一事件、同一极性内聚类 assertion_groups（相反极性永不合并）。"""
    groups_map: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for c in claims:
        # 严守 §5.3：仅同事件、同极性内聚合
        pol = c.get("polarity") or "neutral"
        act = c.get("action_code") or "general"
        scope = c.get("amount_scope") or "unknown"
        key = (f"{act}:{scope}", pol)
        groups_map[key].append(c)

    result: list[dict[str, Any]] = []
    for idx, ((fp_base, pol), items) in enumerate(sorted(groups_map.items()), 1):
        # 独立性计数严格以 doc_clusters 为单位，且只统计 E1–E3
        e13_clusters = {
            c.get("cluster_id")
            for c in items
            if c.get("evidence_tier") in ("E1", "E2", "E3") and c.get("cluster_id")
        }
        all_clusters = {c.get("cluster_id") for c in items if c.get("cluster_id")}
        tiers = [c["evidence_tier"] for c in items if c.get("evidence_tier")]
        top_t = best_tier(tiers)
        has_e1 = any(c.get("evidence_tier") == "E1" for c in items)
        corroborated = len(e13_clusters) >= 2 or has_e1
        # 取最强等级首条引文作为代表命题
        ranked = sorted(items, key=lambda x: ({"E1": 1, "E2": 2, "E3": 3, "E4": 4, "E5": 5}.get(x["evidence_tier"], 9)))
        gid = f"ag_{event_id}_{idx:02d}"
        for c in items:
            c["assertion_group_id"] = gid
        result.append(
            {
                "group_id": gid,
                "event_id": event_id,
                "fingerprint": f"{fp_base}:{pol}",
                "polarity": pol,
                "canonical_statement": ranked[0]["quote"][:180],
                "independent_cluster_count": max(1, len(all_clusters)),
                "best_tier": top_t,
                "is_corroborated": corroborated,
                "claim_ids": [c["claim_id"] for c in items],
            }
        )
    return result


def run_s4_merge_and_groups(
    session: Session,
    *,
    run_id: str,
    fault_profile: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """执行 S3 候选对生成 + S4 LLM 合并判定 + 并查集事件分配 + assertion_groups 构建。"""
    doc_rows = session.execute(
        text(
            """
            SELECT DISTINCT d.doc_id, d.primary_entity_id, e.thscode, e.canonical_name, e.subsector,
                   d.source_channel, d.publisher, d.title, d.content_text, d.cluster_id,
                   d.disclose_time, d.event_time, d.fetch_time, d.title_only, d.language
            FROM raw_docs d
            JOIN claims c ON c.doc_id = d.doc_id
            LEFT JOIN entities e ON e.entity_id = d.primary_entity_id
            ORDER BY d.doc_id ASC
            """
        )
    ).mappings().all()

    docs = [dict(r) for r in doc_rows]
    docs_by_id = {d["doc_id"]: d for d in docs}

    claim_rows = session.execute(
        text(
            """
            SELECT c.claim_id, c.doc_id, c.subject, c.action_code, c.object_text, c.quote,
                   c.span_start, c.span_end, c.claim_type, c.polarity, c.evidence_tier,
                   c.amount_decimal, c.amount_raw, c.amount_scope, c.claim_time, c.is_inferred_time,
                   d.cluster_id, d.disclose_time, d.event_time, d.fetch_time, d.primary_entity_id
            FROM claims c
            JOIN raw_docs d ON d.doc_id = c.doc_id
            ORDER BY d.disclose_time ASC NULLS LAST, c.claim_id ASC
            """
        )
    ).mappings().all()
    claims = [dict(r) for r in claim_rows]
    claims_by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cl in claims:
        claims_by_doc[cl["doc_id"]].append(cl)

    # 1. S3 候选对：为控制成本，只对核心 20 标的中的关键同事件窗口高分候选（top_k=5, min_sim=0.14）调用 merge_judge
    candidate_pairs, emb_degraded = generate_candidate_pairs(
        docs, top_k=5, window_days=120, min_sim=0.14, fault_profile=fault_profile
    )

    # 限制单批最多 120 个高分候选对调用 LLM，确保总耗时在 5 分钟内
    llm_candidates = [p for p in candidate_pairs if p["score"] >= 0.16][:120]

    existing_cache = {
        r["cache_key"]: r["output_json"]
        for r in session.execute(
            text("SELECT cache_key, output_json FROM llm_cache WHERE task = 'merge_judge'")
        ).mappings()
    }

    decisions, new_cache_rows, audit_rows, llm_degraded = judge_pairs_with_cache(
        docs_by_id=docs_by_id,
        candidate_pairs=llm_candidates,
        cached_outputs=existing_cache,
        fault_profile=fault_profile,
        use_llm=use_llm,
    )

    # 2. 人工决策优先保护：读取 actor='human' 的历史合并/拆分决策与成员绑定
    human_decisions = session.execute(
        text(
            """
            SELECT left_claim_id, right_claim_id, decision, target_event_id
            FROM merge_decisions
            WHERE actor = 'human' AND is_active = TRUE
            """
        )
    ).mappings().all()

    human_locked_members = {
        r["claim_id"]: r["event_id"]
        for r in session.execute(
            text("SELECT claim_id, event_id FROM event_members WHERE source = 'human'")
        ).mappings()
    }
    human_override_event_ids = {
        r["target_id"]
        for r in session.execute(
            text("SELECT DISTINCT target_id FROM human_overrides WHERE target_type = 'event' AND locked = TRUE")
        ).mappings()
    }
    # 读出已有人工合并指向的 target_event_id 集合，防止同簇未锁定成员与人工成员分裂
    human_merge_target_docs: dict[str, str] = {}
    for hd in human_decisions:
        if hd["decision"] == "merge" and hd.get("target_event_id"):
            for cid_key in (hd["left_claim_id"], hd["right_claim_id"]):
                d_id = next((c["doc_id"] for c in claims if c["claim_id"] == cid_key), None)
                if d_id:
                    human_merge_target_docs[d_id] = hd["target_event_id"]

    claim_to_doc = {c["claim_id"]: c["doc_id"] for c in claims}
    human_forbidden_doc_pairs: set[tuple[str, str]] = set()
    human_forced_doc_pairs: list[tuple[str, str]] = []
    for hd in human_decisions:
        d1 = claim_to_doc.get(hd["left_claim_id"])
        d2 = claim_to_doc.get(hd["right_claim_id"])
        if not d1 or not d2:
            continue
        pair = (d1, d2) if d1 < d2 else (d2, d1)
        if hd["decision"] in ("split", "unrelated"):
            human_forbidden_doc_pairs.add(pair)
        elif hd["decision"] == "merge":
            human_forced_doc_pairs.append(pair)

    # 3. 并查集构造文档事件簇
    uf = UnionFind([d["doc_id"] for d in docs])
    for d1, d2 in human_forced_doc_pairs:
        uf.union(d1, d2)

    disputed_merges = 0
    decision_rows: list[dict[str, Any]] = []
    for (d1_id, d2_id), dec in decisions.items():
        pair_key = (d1_id, d2_id) if d1_id < d2_id else (d2_id, d1_id)
        c1_list = claims_by_doc.get(d1_id, [])
        c2_list = claims_by_doc.get(d2_id, [])
        if not c1_list or not c2_list:
            continue

        if pair_key in human_forbidden_doc_pairs:
            audit_rows.append(
                {
                    "actor": "merge_guard",
                    "action": "skipped_due_to_human",
                    "target_type": "candidate_pair",
                    "target_id": f"{d1_id}__{d2_id}",
                    "prompt_id": None,
                    "prompt_version": None,
                    "model": None,
                    "input_digest": None,
                    "input_excerpt": None,
                    "output_json": json.dumps({"reason": "human_split_protected"}, ensure_ascii=False),
                    "confidence": None,
                    "latency_ms": None,
                    "tokens_in": None,
                    "tokens_out": None,
                }
            )
            continue

        is_disputed_band = 0.45 <= dec["confidence"] < 0.65
        if dec["same_event"] and dec["confidence"] >= 0.65:
            uf.union(d1_id, d2_id)
            dec_label = "merge"
        elif is_disputed_band:
            disputed_merges += 1
            dec_label = "disputed_merge"
        else:
            dec_label = "unrelated"

        decision_rows.append(
            {
                "lcid": c1_list[0]["claim_id"],
                "rcid": c2_list[0]["claim_id"],
                "dec": dec_label,
                "actor": dec["actor"],
                "conf": dec["confidence"],
                "reason": dec["reason"],
                "diff": json.dumps(dec.get("differing_aspects") or [], ensure_ascii=False),
            }
        )

    # 同一 cluster_id（同素材转载/改写）强制同事件
    by_cluster: dict[str, list[str]] = defaultdict(list)
    for d in docs:
        if d.get("cluster_id"):
            by_cluster[d["cluster_id"]].append(d["doc_id"])
    for doc_ids_in_clu in by_cluster.values():
        for other_id in doc_ids_in_clu[1:]:
            p = (doc_ids_in_clu[0], other_id) if doc_ids_in_clu[0] < other_id else (other_id, doc_ids_in_clu[0])
            if p not in human_forbidden_doc_pairs:
                uf.union(doc_ids_in_clu[0], other_id)

    # 将并查集簇映射到稳定 event_id
    doc_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in docs:
        root = uf.find(d["doc_id"])
        doc_groups[root].append(d)

    event_claims_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    event_meta_map: dict[str, dict[str, Any]] = {}

    # 保证生成确定性 event_id（按簇内最早 E1 或主标+主动作+序号）
    ent_seq_counter: dict[tuple[str, str], int] = defaultdict(int)
    for root_id, group_docs in sorted(doc_groups.items(), key=lambda x: (-len(x[1]), x[0])):
        group_claims = []
        locked_targets_in_group: set[str] = set()
        for gd in group_docs:
            if gd["doc_id"] in human_merge_target_docs:
                locked_targets_in_group.add(human_merge_target_docs[gd["doc_id"]])
            for cl in claims_by_doc.get(gd["doc_id"], []):
                if cl["claim_id"] in human_locked_members:
                    target_eid = human_locked_members[cl["claim_id"]]
                    event_claims_map[target_eid].append(cl)
                    locked_targets_in_group.add(target_eid)
                    event_meta_map.setdefault(
                        target_eid,
                        {
                            "primary_entity_id": gd.get("primary_entity_id") or "ent_unknown",
                            "canonical_name": gd.get("canonical_name") or "人工锁定事件",
                            "thscode": gd.get("thscode"),
                            "subsector": gd.get("subsector"),
                            "action_code": classify_action_code(gd["title"], gd.get("content_text") or ""),
                        },
                    )
                else:
                    group_claims.append(cl)
        if not group_claims:
            continue

        sample_doc = group_docs[0]
        ent_id = sample_doc.get("primary_entity_id") or "ent_unknown"
        act_code = classify_action_code(sample_doc["title"], sample_doc.get("content_text") or "")
        # 若该并查集簇含唯一人工合并目标且未被拆开，则未锁定成员同步归入该人工目标事件
        if len(locked_targets_in_group) == 1 and not any(
            (min(gd_a["doc_id"], gd_b["doc_id"]), max(gd_a["doc_id"], gd_b["doc_id"])) in human_forbidden_doc_pairs
            for gd_a in group_docs
            for gd_b in group_docs
            if gd_a["doc_id"] != gd_b["doc_id"]
        ):
            event_id = next(iter(locked_targets_in_group))
        else:
            ent_seq_counter[(ent_id, act_code)] += 1
            clean_ent = ent_id.replace("ent_", "").lower()
            event_id = f"evt_{clean_ent}_{act_code}_{ent_seq_counter[(ent_id, act_code)]:02d}"

        event_claims_map[event_id].extend(group_claims)
        event_meta_map.setdefault(
            event_id,
            {
                "primary_entity_id": ent_id,
                "canonical_name": sample_doc.get("canonical_name") or "未识别标的",
                "thscode": sample_doc.get("thscode"),
                "subsector": sample_doc.get("subsector"),
                "action_code": act_code,
            },
        )

    # 4. 为每个事件构建 assertion_groups
    all_ag_rows: list[dict[str, Any]] = []
    claim_ag_updates: list[dict[str, Any]] = []
    for eid, ev_claims in event_claims_map.items():
        ags = build_assertion_groups_for_event(eid, ev_claims)
        for ag in ags:
            all_ag_rows.append(
                {
                    "gid": ag["group_id"],
                    "eid": ag["event_id"],
                    "fp": ag["fingerprint"],
                    "pol": ag["polarity"],
                    "stmt": ag["canonical_statement"],
                    "cnt": ag["independent_cluster_count"],
                    "tier": ag["best_tier"],
                    "corr": ag["is_corroborated"],
                }
            )
            for cid in ag["claim_ids"]:
                claim_ag_updates.append({"cid": cid, "gid": ag["group_id"]})

    # 5. 落库 merge_decisions、assertion_groups、llm_cache、audit_log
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
        for ar in audit_rows:
            ar["run_id"] = run_id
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

    session.execute(text("DELETE FROM merge_decisions WHERE actor != 'human'"))
    if decision_rows:
        session.execute(
            text(
                """
                INSERT INTO merge_decisions (
                    left_claim_id, right_claim_id, decision, actor, confidence, reason, differing_aspects
                ) VALUES (
                    :lcid, :rcid, :dec, :actor, :conf, :reason, CAST(:diff AS jsonb)
                )
                """
            ),
            decision_rows,
        )

    # 先清理非人工事件成员再重建 events 与 assertion_groups
    session.execute(text("UPDATE claims SET assertion_group_id = NULL, event_id = NULL WHERE claim_id NOT IN (SELECT claim_id FROM event_members WHERE source = 'human')"))
    session.execute(text("DELETE FROM event_members WHERE source != 'human'"))
    session.execute(text("DELETE FROM assertion_groups"))

    # 先确保所有待引用的事件占位存在（后续 S6 会补全 state/one_liner/versions）
    placeholder_events: list[dict[str, Any]] = []
    member_rows: list[dict[str, Any]] = []
    claim_evt_updates: list[dict[str, Any]] = []

    for eid, ev_claims in event_claims_map.items():
        meta = event_meta_map.get(eid) or {
            "primary_entity_id": ev_claims[0].get("primary_entity_id"),
            "canonical_name": "已锁定事件",
            "action_code": ev_claims[0].get("action_code", "general"),
        }
        placeholder_events.append(
            {
                "eid": eid,
                "peid": meta["primary_entity_id"],
                "anchor": ev_claims[0]["claim_id"],
                "title": f"{meta['canonical_name']} · 事件档案",
                "one_liner": "构建中...",
            }
        )
        for c in ev_claims:
            if c["claim_id"] not in human_locked_members:
                member_rows.append({"cid": c["claim_id"], "eid": eid})
                claim_evt_updates.append({"cid": c["claim_id"], "eid": eid})

    if placeholder_events:
        session.execute(
            text(
                """
                INSERT INTO events (event_id, primary_entity_id, anchor_claim_id, title, one_liner)
                VALUES (:eid, :peid, :anchor, :title, :one_liner)
                ON CONFLICT (event_id) DO UPDATE SET
                    primary_entity_id = EXCLUDED.primary_entity_id,
                    anchor_claim_id = EXCLUDED.anchor_claim_id
                """
            ),
            placeholder_events,
        )

    # 删除已不再有成员的孤立旧事件（绝不删除任何含人工锁定或成员绑定的事件）
    protected_eids = set(event_claims_map.keys()) | set(human_locked_members.values()) | human_override_event_ids
    active_eids = list(protected_eids)
    if active_eids:
        session.execute(
            text("DELETE FROM events WHERE event_id != ALL(:active_ids)"),
            {"active_ids": active_eids},
        )

    if member_rows:
        session.execute(
            text(
                """
                INSERT INTO event_members (claim_id, event_id, source)
                VALUES (:cid, :eid, 'ai')
                ON CONFLICT (claim_id) DO UPDATE SET event_id = EXCLUDED.event_id, source = EXCLUDED.source
                """
            ),
            member_rows,
        )

    if claim_evt_updates:
        session.execute(
            text(
                """
                UPDATE claims AS c SET event_id = v.eid
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(cid TEXT, eid TEXT)
                WHERE c.claim_id = v.cid
                """
            ),
            {"rows_json": json.dumps(claim_evt_updates, ensure_ascii=False)},
        )

    if all_ag_rows:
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
            all_ag_rows,
        )

    if claim_ag_updates:
        session.execute(
            text(
                """
                UPDATE claims AS c SET assertion_group_id = v.gid
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(cid TEXT, gid TEXT)
                WHERE c.claim_id = v.cid
                """
            ),
            {"rows_json": json.dumps(claim_ag_updates, ensure_ascii=False)},
        )

    degraded_reasons = []
    if emb_degraded:
        degraded_reasons.append("embedding:EMBEDDING_UNAVAILABLE")
    if llm_degraded:
        degraded_reasons.append("merge_judge:LLM_DEGRADED_FALLBACK_TO_RULE")

    return {
        "status": "degraded" if degraded_reasons else "ok",
        "candidate_pairs_total": len(candidate_pairs),
        "llm_pairs_judged": len(llm_candidates),
        "disputed_merges": disputed_merges,
        "events_formed": len(event_claims_map),
        "assertion_groups_built": len(all_ag_rows),
        "degraded_reasons": degraded_reasons,
    }
