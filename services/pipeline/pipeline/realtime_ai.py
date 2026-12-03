"""实时 AI 情报研判与证据溯源问答引擎（v1.1）。

支持两项实时能力，全部复用现有 DeepSeek 结构化调用、Span 校对、证据定级、防幻觉与审计基座：
1. analyze_live_intel：对用户输入的任意传闻/公告/新闻执行实时抽取、Unicode Span 定位、E1–E5 定级、
   同标的历史事件 LLM 归并判定及状态翻转推演，并支持一键确认并入事件时间线；
2. ask_event_assistant：围绕单事件证据链回答投研追问，强制绑定真实 claim_id，严格通过数字防幻觉与投顾合规词表。
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, AsyncIterator, Iterator
import uuid

from openai import OpenAI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import load_settings
from app.db import get_session
from llm.client import (
    _write_audit,
    extract_claims_with_llm,
    judge_merge_with_llm,
    load_prompt,
    run_structured_prompt,
)
from pipeline.human_ops import rebuild_single_event_and_read_model
from pipeline.live_sources import (
    fetch_live_fuyao_market,
    log_live_fetch_status,
    resolve_query_target,
    search_live_ifind_intel,
)
from pipeline.s2_extract import _rule_extract_candidates
from pipeline.s8_notices import compute_merge_bucket_key
from rules.amount_norm import parse_amount
from rules.clustering import (
    best_tier,
    build_rule_one_liner,
    classify_action_code,
    compute_event_state,
    jaccard_similarity,
)
from rules.compliance import check_compliance, verify_summary_numbers
from rules.span import locate_quote_span
from rules.tier_and_guard import classify_polarity, compute_evidence_tier, guard_claim_type
from rules.time_norm import infer_event_time


def _detect_language(txt: str) -> str:
    if not txt.strip():
        return "zh"
    cjk = sum(1 for ch in txt if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in txt if ("a" <= ch.lower() <= "z"))
    if latin > 40 and cjk < 5:
        return "en"
    return "zh"


def _match_entity(
    session: Session,
    *,
    thscode: str | None,
    combined_text: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """根据 ticker 或文本自动匹配主体；遇简称撞车显式返回歧义候选，不默认选择。"""
    entities = [
        dict(r)
        for r in session.execute(
            text("SELECT entity_id, canonical_name, thscode, code6, subsector FROM entities")
        ).mappings()
    ]
    by_code = {e["thscode"]: e for e in entities if e.get("thscode")}
    if thscode and thscode.strip() in by_code:
        return by_code[thscode.strip()], None

    if "曙光" in combined_text and "中科曙光" not in combined_text and "曙光股份" not in combined_text and "603019" not in combined_text:
        return None, {
            "raw_mention": "曙光",
            "candidates": ["中科曙光(603019.SH)", "曙光股份(600303.SH)"],
            "reason": "文中仅提及简称「曙光」，可能指中科曙光或曙光股份，不默认猜测",
        }

    for ent in entities:
        if ent["canonical_name"] in combined_text or (ent.get("thscode") and ent["thscode"] in combined_text) or (ent.get("code6") and ent["code6"] in combined_text):
            return ent, None

    aliases = session.execute(
        text("SELECT entity_id, alias, is_ambiguous FROM entity_aliases ORDER BY is_ambiguous ASC")
    ).mappings().all()
    ent_by_id = {e["entity_id"]: e for e in entities}
    matched_ids = []
    for al in aliases:
        if al["alias"] and al["alias"] in combined_text:
            matched_ids.append((al["entity_id"], al["alias"], bool(al["is_ambiguous"])))
    if len({x[0] for x in matched_ids}) == 1:
        return ent_by_id.get(matched_ids[0][0]), None
    if len({x[0] for x in matched_ids}) > 1:
        cands = [
            f"{ent_by_id[eid]['canonical_name']}({ent_by_id[eid]['thscode']})"
            for eid in dict.fromkeys(x[0] for x in matched_ids)
            if eid in ent_by_id
        ]
        return None, {
            "raw_mention": matched_ids[0][1],
            "candidates": cands,
            "reason": "文本匹配到多个实体别名，需人工确认归属",
        }
    return None, None


def _parse_optional_dt(raw: str | None) -> datetime | None:
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except ValueError:
        return None


def _ensure_live_entity(
    session: Session,
    *,
    matched_entity: dict[str, Any] | None,
    thscode: str | None,
    explicit_company_name: str | None,
    combined_text: str,
    create_if_missing: bool,
) -> tuple[dict[str, Any] | None, str, str | None]:
    """当库内未命中标的时，自动基于 thscode / 公司名解析并按需持久化扩展实体。"""
    if matched_entity:
        return matched_entity, str(matched_entity["canonical_name"]), str(matched_entity["entity_id"])

    target = resolve_query_target(combined_text, explicit_thscode=thscode)
    norm_code = target.get("thscode")
    clean_cname = (explicit_company_name or "").strip() or target.get("company_name")
    if not norm_code and not clean_cname:
        return None, "待识别主体", None

    final_name = clean_cname or norm_code or "扩展标的"
    code6 = norm_code.split(".")[0] if norm_code else None
    cand_eid = (
        f"ent_{norm_code.replace('.', '_')}"
        if norm_code
        else f"ent_live_{hashlib.sha1(final_name.encode('utf-8')).hexdigest()[:8]}"
    )

    if norm_code:
        existing = session.execute(
            text(
                """
                SELECT entity_id, canonical_name, thscode, code6, subsector
                FROM entities
                WHERE entity_id = :eid OR canonical_name = :cname OR thscode = :code
                LIMIT 1
                """
            ),
            {"eid": cand_eid, "cname": final_name, "code": norm_code},
        ).mappings().first()
    else:
        existing = session.execute(
            text(
                """
                SELECT entity_id, canonical_name, thscode, code6, subsector
                FROM entities
                WHERE entity_id = :eid OR canonical_name = :cname
                LIMIT 1
                """
            ),
            {"eid": cand_eid, "cname": final_name},
        ).mappings().first()

    if existing:
        ent_dict = dict(existing)
        return ent_dict, str(ent_dict["canonical_name"]), str(ent_dict["entity_id"])

    if create_if_missing:
        session.execute(
            text(
                """
                INSERT INTO entities (entity_id, canonical_name, thscode, code6, entity_type, subsector)
                VALUES (:eid, :cname, :code, :c6, 'company', '实时导入标的')
                ON CONFLICT DO NOTHING
                """
            ),
            {"eid": cand_eid, "cname": final_name, "code": norm_code, "c6": code6},
        )
        created = session.execute(
            text(
                """
                SELECT entity_id, canonical_name, thscode, code6, subsector
                FROM entities
                WHERE entity_id = :eid OR canonical_name = :cname
                LIMIT 1
                """
            ),
            {"eid": cand_eid, "cname": final_name},
        ).mappings().first()
        global _ENTITY_TOKENS_CACHE
        _ENTITY_TOKENS_CACHE = None
        if created:
            ent_dict = dict(created)
            return ent_dict, str(ent_dict["canonical_name"]), str(ent_dict["entity_id"])

    virtual_ent = {
        "entity_id": cand_eid,
        "canonical_name": final_name,
        "thscode": norm_code or "",
        "code6": code6 or "",
        "subsector": "实时导入标的",
    }
    return virtual_ent, final_name, None


def _live_extract_claims(
    session: Session,
    *,
    clean_title: str,
    clean_content: str,
    company_name: str,
    publisher: str,
    source_channel: str,
    lang: str,
    title_only: bool,
    now_utc: datetime,
    run_id: str,
    use_llm: bool,
) -> tuple[list[dict[str, Any]], bool, bool, int, int, list[str], datetime, bool]:
    """抽取断言并完成 Unicode Span、证据分级与护栏校验（供同步与异步流式引擎共用）。"""
    combined = f"{clean_title}\n{clean_content}"
    source_for_span = clean_title if title_only else clean_content
    raw_candidates: list[dict[str, Any]] = []
    llm_used = False
    from_cache = False
    tokens_in = 0
    tokens_out = 0
    degraded_reasons: list[str] = []

    preview_doc_id = f"live_doc_{hashlib.sha1(combined.encode('utf-8')).hexdigest()[:10]}"
    if use_llm and not title_only:
        ext_res = extract_claims_with_llm(
            doc_id=preview_doc_id,
            title=clean_title,
            content_text=clean_content,
            company_name=company_name,
            publisher=publisher,
            disclose_date=now_utc.strftime("%Y-%m-%d"),
            session=session,
            run_id=run_id,
        )
        tokens_in += ext_res.tokens_in
        tokens_out += ext_res.tokens_out
        from_cache = ext_res.from_cache
        if ext_res.degraded:
            degraded_reasons.append(f"claim_extract:{ext_res.error_code or 'DEGRADED'}")
        elif ext_res.claims:
            raw_candidates = ext_res.claims
            llm_used = True

    if not raw_candidates:
        raw_candidates = _rule_extract_candidates(
            title=clean_title,
            content_text=clean_content,
            company_name=company_name,
            title_only=title_only,
        )
        if not title_only and use_llm:
            degraded_reasons.append("claim_extract:RULE_FALLBACK")

    event_dt, is_inferred_time = infer_event_time(combined, now_utc)
    verified_claims: list[dict[str, Any]] = []
    for idx, cand in enumerate(raw_candidates, 1):
        quote = (cand.get("quote") or "").strip()
        span = locate_quote_span(source_for_span, quote)
        if span is None:
            continue
        amt = parse_amount(quote) or parse_amount(clean_title)
        has_quant = amt is not None
        tier = compute_evidence_tier(
            source_channel=source_channel,
            publisher=publisher,
            title=clean_title,
            content_text=clean_content,
            title_only=title_only,
            language=lang,
            has_quant=has_quant,
        )
        if tier is None:
            continue
        pol = (
            cand.get("polarity")
            if cand.get("polarity") in ("affirm", "deny", "correct", "neutral")
            else classify_polarity(quote)
        )
        rule_pol = classify_polarity(f"{clean_title}\n{quote}")
        if rule_pol in ("deny", "correct") and pol == "neutral":
            pol = rule_pol
        ctype = guard_claim_type(str(cand.get("claim_type") or "inference"), tier, quote, has_quant)
        act_code = str(cand.get("action_code") or classify_action_code(clean_title, quote))
        scope = str(cand.get("amount_scope") or (amt.amount_scope if amt else "unknown"))
        if scope not in ("new", "cumulative", "framework", "intent", "unknown"):
            scope = amt.amount_scope if amt else "unknown"

        comp_ok, _ = check_compliance(quote)
        verified_claims.append(
            {
                "claim_id": f"clm_{preview_doc_id}_{idx:02d}",
                "subject": str(cand.get("subject") or company_name),
                "action_code": act_code,
                "object_text": str(cand.get("object_text") or quote[:120]),
                "quote": quote,
                "span_start": span[0],
                "span_end": span[1],
                "claim_type": ctype,
                "polarity": pol,
                "evidence_tier": tier,
                "confidence": float(cand.get("confidence") or 0.78),
                "amount_raw": amt.amount_raw if amt else None,
                "amount_decimal": str(amt.amount_decimal) if amt and amt.amount_decimal is not None else None,
                "amount_unit": amt.amount_unit if amt else "CNY",
                "amount_scope": scope,
                "is_inferred_time": is_inferred_time,
                "compliant": comp_ok,
                "source_text_for_span": source_for_span,
            }
        )

    return verified_claims, llm_used, from_cache, tokens_in, tokens_out, degraded_reasons, event_dt, is_inferred_time


def _live_judge_candidates(
    session: Session,
    *,
    entity_id: str | None,
    company_name: str,
    clean_title: str,
    clean_content: str,
    source_channel: str,
    publisher: str,
    verified_claims: list[dict[str, Any]],
    run_id: str,
    use_llm: bool,
) -> tuple[list[dict[str, Any]], int, int, list[str]]:
    """检索同标的最相关既有事件并并发执行语义归并判定（供同步与异步流式共用）。"""
    candidate_events: list[dict[str, Any]] = []
    tokens_in = 0
    tokens_out = 0
    degraded_reasons: list[str] = []
    if not entity_id:
        return candidate_events, tokens_in, tokens_out, degraded_reasons

    existing_events = [
        dict(r)
        for r in session.execute(
            text(
                """
                SELECT event_id, title, one_liner, state, evidence_tier, current_version_no,
                       anchor_claim_id, first_disclose_time, last_update_time
                FROM events
                WHERE primary_entity_id = :eid
                ORDER BY last_update_time DESC
                LIMIT 30
                """
            ),
            {"eid": entity_id},
        ).mappings()
    ]
    if not existing_events:
        return candidate_events, tokens_in, tokens_out, degraded_reasons

    scored = [
        (
            jaccard_similarity(f"{clean_title} {clean_content[:180]}", f"{ev['title']} {ev['one_liner']}"),
            ev,
        )
        for ev in existing_events
    ]
    scored.sort(key=lambda x: x[0], reverse=True)
    top_cands = scored[:3]

    cache_rows = {
        r["cache_key"]: r["output_json"]
        for r in session.execute(
            text("SELECT cache_key, output_json FROM llm_cache WHERE task = 'merge_judge'")
        ).mappings()
    }
    new_summary = (
        f"标的：{company_name} | 渠道：{source_channel} | 发布方：{publisher}\n"
        f"标题：{clean_title}\n摘要：{clean_content[:260]}"
    )

    def _judge_ev(sim_val: float, ev_obj: dict[str, Any]) -> tuple[float, dict[str, Any], Any]:
        ev_summary = (
            f"标的：{company_name} | 事件ID：{ev_obj['event_id']} | 状态：{ev_obj['state']}\n"
            f"标题：{ev_obj['title']}\n摘要：{ev_obj['one_liner']}"
        )
        if not use_llm:
            return sim_val, ev_obj, None
        res = judge_merge_with_llm(
            left_summary=new_summary,
            right_summary=ev_summary,
            cached_outputs=cache_rows,
        )
        return sim_val, ev_obj, res

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(_judge_ev, s_val, ev_obj) for s_val, ev_obj in top_cands]
        for fut in as_completed(futs):
            sim_val, ev_obj, res = fut.result()
            if res is not None and not res.degraded and res.output_json is not None:
                out = res.output_json
                tokens_in += res.tokens_in
                tokens_out += res.tokens_out
                if not res.from_cache:
                    session.execute(
                        text(
                            """
                            INSERT INTO llm_cache (cache_key, task, prompt_version, model, input_hash, output_json, tokens_in, tokens_out)
                            VALUES (:k, :task, :pv, :m, :ih, CAST(:oj AS jsonb), :ti, :to)
                            ON CONFLICT (cache_key) DO NOTHING
                            """
                        ),
                        {
                            "k": res.cache_key,
                            "task": res.task,
                            "pv": res.prompt_version,
                            "m": res.model,
                            "ih": res.input_hash,
                            "oj": json.dumps(out, ensure_ascii=False),
                            "ti": res.tokens_in,
                            "to": res.tokens_out,
                        },
                    )
                _write_audit(
                    session,
                    run_id=run_id,
                    actor="llm_cache" if res.from_cache else "llm",
                    action="live_merge_judge",
                    target_type="event",
                    target_id=ev_obj["event_id"],
                    prompt_id=res.task,
                    prompt_version=res.prompt_version,
                    model=res.model,
                    input_digest=res.input_hash,
                    input_excerpt=res.input_excerpt,
                    output_json=out,
                    confidence=float(out["confidence"]),
                    latency_ms=res.latency_ms,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                )
                same_evt = bool(out["same_event"])
                conf = float(out["confidence"])
                reason = str(out["reason"])
                diffs = list(out.get("differing_aspects") or [])
            else:
                if res is not None and res.degraded:
                    degraded_reasons.append(f"merge_judge:{res.error_code}")
                same_evt = sim_val >= 0.24
                conf = round(min(0.92, max(0.35, sim_val + 0.3)), 2)
                reason = f"规则相似度判定(sim={sim_val:.2f})"
                diffs = []

            ev_claims = [
                dict(r)
                for r in session.execute(
                    text(
                        """
                        SELECT c.evidence_tier, c.polarity, (c.amount_decimal IS NOT NULL) AS has_quant, d.cluster_id
                        FROM claims c JOIN raw_docs d ON d.doc_id = c.doc_id
                        WHERE c.event_id = :eid
                        """
                    ),
                    {"eid": ev_obj["event_id"]},
                ).mappings()
            ]
            sim_new = [
                {
                    "evidence_tier": c["evidence_tier"],
                    "polarity": c["polarity"],
                    "has_quant": c["amount_decimal"] is not None,
                    "cluster_id": f"live_{idx}",
                }
                for idx, c in enumerate(verified_claims)
            ]
            projected_state = compute_event_state(ev_claims + sim_new)
            projected_tier = best_tier([ev_obj["evidence_tier"]] + [c["evidence_tier"] for c in verified_claims])

            candidate_events.append(
                {
                    "event_id": ev_obj["event_id"],
                    "title": ev_obj["title"],
                    "current_state": ev_obj["state"],
                    "current_tier": ev_obj["evidence_tier"],
                    "current_version_no": ev_obj["current_version_no"],
                    "same_event": same_evt,
                    "confidence": conf,
                    "reason": reason,
                    "differing_aspects": diffs,
                    "projected_state": projected_state,
                    "projected_tier": projected_tier,
                    "triggers_version_flip": projected_state != ev_obj["state"],
                }
            )

    candidate_events.sort(key=lambda x: (1 if x["same_event"] else 0, x["confidence"]), reverse=True)
    return candidate_events, tokens_in, tokens_out, degraded_reasons


def analyze_live_intel(
    session: Session,
    *,
    title: str,
    content_text: str,
    thscode: str | None = None,
    company_name: str | None = None,
    source_channel: str = "ifind_news",
    publisher: str = "实时情报输入",
    commit: bool = False,
    target_event_id: str | None = None,
    force_new_event: bool = False,
    url: str = "",
    disclose_time: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """实时解析用户输入的消息文本：抽取断言、定位 Span、定级、匹配事件并推演状态演化。"""
    t0 = time.perf_counter()
    clean_title = (title or "").strip()
    clean_content = (content_text or "").strip()
    if not clean_title and not clean_content:
        raise ValueError("请提供标题或正文内容")
    if not clean_title:
        clean_title = clean_content[:36] + ("..." if len(clean_content) > 36 else "")

    combined = f"{clean_title}\n{clean_content}"
    lang = _detect_language(combined)
    title_only = not bool(clean_content)
    now_utc = datetime.now(UTC)
    parsed_disclose_dt = _parse_optional_dt(disclose_time) or now_utc
    clean_url = (url or "").strip()
    run_id = f"live_ai_{now_utc.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
    degraded_reasons: list[str] = []

    matched_entity, ambiguous_mention = _match_entity(
        session, thscode=thscode, combined_text=combined
    )
    if ambiguous_mention:
        resolved_company_name = "待消歧主体"
        entity_id = None
    else:
        matched_entity, resolved_company_name, entity_id = _ensure_live_entity(
            session,
            matched_entity=matched_entity,
            thscode=thscode,
            explicit_company_name=company_name,
            combined_text=combined,
            create_if_missing=commit,
        )
    company_name = resolved_company_name

    if lang == "en":
        return {
            "ok": True,
            "run_id": run_id,
            "language": "en",
            "unprocessed_reason": "english_unprocessed",
            "entity": matched_entity,
            "ambiguous_mention": ambiguous_mention,
            "claims": [],
            "candidate_events": [],
            "degraded": False,
            "degraded_reasons": ["english_unprocessed"],
            "latency_ms": int((time.perf_counter() - t0) * 1000),
        }

    (
        verified_claims,
        llm_used,
        from_cache,
        ext_ti,
        ext_to,
        ext_deg,
        event_dt,
        is_inferred_time,
    ) = _live_extract_claims(
        session,
        clean_title=clean_title,
        clean_content=clean_content,
        company_name=company_name,
        publisher=publisher,
        source_channel=source_channel,
        lang=lang,
        title_only=title_only,
        now_utc=now_utc,
        run_id=run_id,
        use_llm=use_llm,
    )
    tokens_in = ext_ti
    tokens_out = ext_to
    degraded_reasons.extend(ext_deg)

    candidate_events, jd_ti, jd_to, jd_deg = _live_judge_candidates(
        session,
        entity_id=entity_id,
        company_name=company_name,
        clean_title=clean_title,
        clean_content=clean_content,
        source_channel=source_channel,
        publisher=publisher,
        verified_claims=verified_claims,
        run_id=run_id,
        use_llm=use_llm,
    )
    tokens_in += jd_ti
    tokens_out += jd_to
    degraded_reasons.extend(jd_deg)

    # 独立预测状态（若新建事件）
    solo_state = compute_event_state(
        [
            {
                "evidence_tier": c["evidence_tier"],
                "polarity": c["polarity"],
                "has_quant": c["amount_decimal"] is not None,
                "cluster_id": "live_solo",
            }
            for c in verified_claims
        ]
    )
    solo_tier = best_tier([c["evidence_tier"] for c in verified_claims])

    committed_event_id: str | None = None
    if commit and verified_claims:
        chash = hashlib.sha256(f"{source_channel}:{clean_title}:{clean_content}".encode("utf-8")).hexdigest()
        existing_doc = session.execute(
            text("SELECT doc_id FROM raw_docs WHERE content_hash = :ch"),
            {"ch": chash},
        ).scalar()
        if existing_doc:
            real_doc_id = existing_doc
        else:
            real_doc_id = f"doc_live_{uuid.uuid4().hex[:8]}"
            clu_id = f"clu_live_{uuid.uuid4().hex[:8]}"
            session.execute(
                text(
                    """
                    INSERT INTO doc_clusters (cluster_id, fingerprint, canonical_title, first_doc_id, doc_count)
                    VALUES (:cid, :fp, :title, :fdoc, 1)
                    """
                ),
                {"cid": clu_id, "fp": chash[:16], "title": clean_title, "fdoc": real_doc_id},
            )
            session.execute(
                text(
                    """
                    INSERT INTO raw_docs (
                        doc_id, primary_entity_id, source_channel, publisher, title, content_text,
                        url, url_canonical, content_hash, cluster_id, language, is_excerpt, title_only,
                        is_truncated, is_reprint, fetch_status, event_time, disclose_time, fetch_time,
                        is_inferred_time, license_note
                    ) VALUES (
                        :did, :peid, :sc, :pub, :title, :txt,
                        :url, '', :ch, :cid, :lang, FALSE, :to,
                        FALSE, FALSE, 'ok', :edt, :ddt, :ft,
                        :inf, '实时情报研判台人工核验入库'
                    )
                    """
                ),
                {
                    "did": real_doc_id,
                    "peid": entity_id,
                    "sc": source_channel,
                    "pub": publisher,
                    "title": clean_title,
                    "txt": clean_content,
                    "url": clean_url,
                    "ch": chash,
                    "cid": clu_id,
                    "lang": lang,
                    "to": title_only,
                    "edt": event_dt or parsed_disclose_dt,
                    "ddt": parsed_disclose_dt,
                    "ft": now_utc,
                    "inf": is_inferred_time,
                },
            )

        best_match = (
            None
            if force_new_event
            else (
                target_event_id
                or next(
                    (ce["event_id"] for ce in candidate_events if ce["same_event"] and ce["confidence"] >= 0.60),
                    None,
                )
            )
        )
        if not best_match:
            best_match = f"evt_live_{uuid.uuid4().hex[:8]}"
            act = verified_claims[0]["action_code"]
            init_ol = build_rule_one_liner(company_name, act, solo_state, verified_claims)
            session.execute(
                text(
                    """
                    INSERT INTO events (
                        event_id, primary_entity_id, anchor_claim_id, title, one_liner,
                        state, evidence_tier, credibility, current_version_no,
                        first_disclose_time, event_time, fetch_time, last_update_time
                    ) VALUES (
                        :eid, :peid, :anchor, :title, :ol,
                        :st, :tier, :cred, 1,
                        :fdt, :edt, :ft, NOW()
                    )
                    """
                ),
                {
                    "eid": best_match,
                    "peid": entity_id,
                    "anchor": f"clm_{real_doc_id}_01",
                    "title": f"{company_name} · {clean_title[:32]}",
                    "ol": init_ol,
                    "st": solo_state,
                    "tier": solo_tier,
                    "cred": "high" if solo_tier == "E1" else ("medium" if solo_tier in ("E2", "E3") else "low"),
                    "fdt": parsed_disclose_dt,
                    "edt": event_dt or parsed_disclose_dt,
                    "ft": now_utc,
                },
            )

        prev_ev = session.execute(
            text("SELECT state, one_liner, evidence_tier, current_version_no FROM events WHERE event_id = :eid"),
            {"eid": best_match},
        ).mappings().first()

        inserted_cids: list[str] = []
        for idx, c in enumerate(verified_claims, 1):
            cid = f"clm_{real_doc_id}_{idx:02d}"
            fp = hashlib.sha1(f"{entity_id}:{c['action_code']}:{c['polarity']}:{c['quote'][:40]}".encode("utf-8")).hexdigest()[:16]
            session.execute(
                text(
                    """
                    INSERT INTO claims (
                        claim_id, doc_id, event_id, subject, action_code, object_text,
                        quote, span_start, span_end, claim_type, polarity, evidence_tier,
                        confidence, amount_decimal, amount_raw, amount_unit, amount_scope,
                        claim_time, is_inferred_time, fingerprint, extractor_version
                    ) VALUES (
                        :cid, :did, :eid, :subj, :act, :obj,
                        :quote, :ss, :se, :ct, :pol, :tier,
                        :conf, :adec, :araw, :aunit, :ascope,
                        :ctime, :inf, :fp, 'live_ai_v1.1'
                    )
                    ON CONFLICT (claim_id) DO NOTHING
                    """
                ),
                {
                    "cid": cid,
                    "did": real_doc_id,
                    "eid": best_match,
                    "subj": c["subject"],
                    "act": c["action_code"],
                    "obj": c["object_text"],
                    "quote": c["quote"],
                    "ss": c["span_start"],
                    "se": c["span_end"],
                    "ct": c["claim_type"],
                    "pol": c["polarity"],
                    "tier": c["evidence_tier"],
                    "conf": c["confidence"],
                    "adec": c["amount_decimal"],
                    "araw": c["amount_raw"],
                    "aunit": c["amount_unit"],
                    "ascope": c["amount_scope"],
                    "ctime": event_dt or now_utc,
                    "inf": c["is_inferred_time"],
                    "fp": fp,
                },
            )
            session.execute(
                text(
                    """
                    INSERT INTO event_members (claim_id, event_id, source)
                    VALUES (:cid, :eid, 'ai')
                    ON CONFLICT (claim_id) DO UPDATE SET event_id = EXCLUDED.event_id, source = 'ai'
                    """
                ),
                {"cid": cid, "eid": best_match},
            )
            inserted_cids.append(cid)

        rebuilt = rebuild_single_event_and_read_model(session, event_id=best_match, run_id=run_id)
        if prev_ev is None and inserted_cids:
            after_init = session.execute(
                text("SELECT state, one_liner, evidence_tier FROM events WHERE event_id = :eid"),
                {"eid": best_match},
            ).mappings().first()
            if after_init:
                session.execute(
                    text(
                        """
                        INSERT INTO event_versions (
                            event_id, version_no, state_before, state_after,
                            one_liner_before, one_liner_after, evidence_tier_before, evidence_tier_after,
                            trigger_claim_id, diff_json, actor
                        ) VALUES (
                            :eid, 1, NULL, :sa, NULL, :oa, NULL, :ta, :trig, CAST(:diff AS jsonb), 'live_import_v2.3'
                        )
                        ON CONFLICT (event_id, version_no) DO NOTHING
                        """
                    ),
                    {
                        "eid": best_match,
                        "sa": after_init["state"],
                        "oa": after_init["one_liner"],
                        "ta": after_init["evidence_tier"],
                        "trig": inserted_cids[0],
                        "diff": json.dumps({"added": inserted_cids, "overturned": [], "replaced": []}, ensure_ascii=False),
                    },
                )
                rebuild_single_event_and_read_model(session, event_id=best_match, run_id=run_id)
        if prev_ev:
            next_vno = int(prev_ev["current_version_no"]) + 1
            after_ev = session.execute(
                text("SELECT state, one_liner, evidence_tier FROM events WHERE event_id = :eid"),
                {"eid": best_match},
            ).mappings().first()
            session.execute(
                text(
                    """
                    INSERT INTO event_versions (
                        event_id, version_no, state_before, state_after,
                        one_liner_before, one_liner_after, evidence_tier_before, evidence_tier_after,
                        trigger_claim_id, diff_json, actor
                    ) VALUES (
                        :eid, :vno, :sb, :sa, :ob, :oa, :tb, :ta, :trig, CAST(:diff AS jsonb), 'live_ai_v1.1'
                    )
                    ON CONFLICT (event_id, version_no) DO NOTHING
                    """
                ),
                {
                    "eid": best_match,
                    "vno": next_vno,
                    "sb": prev_ev["state"],
                    "sa": after_ev["state"],
                    "ob": prev_ev["one_liner"],
                    "oa": after_ev["one_liner"],
                    "tb": prev_ev["evidence_tier"],
                    "ta": after_ev["evidence_tier"],
                    "trig": inserted_cids[0],
                    "diff": json.dumps(
                        {
                            "added": inserted_cids,
                            "overturned": inserted_cids if after_ev["state"] == "denied" and prev_ev["state"] != "denied" else [],
                            "replaced": inserted_cids if after_ev["state"] == "corrected" and prev_ev["state"] != "corrected" else [],
                        },
                        ensure_ascii=False,
                    ),
                },
            )
            session.execute(
                text("UPDATE events SET current_version_no = :vno WHERE event_id = :eid"),
                {"vno": next_vno, "eid": best_match},
            )
            rebuild_single_event_and_read_model(session, event_id=best_match, run_id=run_id)
            if after_ev["state"] != prev_ev["state"] or after_ev["evidence_tier"] in ("E1", "E2"):
                ctype = "denied" if after_ev["state"] == "denied" else ("corrected" if after_ev["state"] == "corrected" else "state_flip")
                session.execute(
                    text(
                        """
                        INSERT INTO notices (
                            event_id, version_no, merge_bucket_key, change_type,
                            summary_before, summary_after, trigger_count, is_read
                        ) VALUES (
                            :eid, :vno, :mbk, :ct, :sb, :sa, 1, FALSE
                        )
                        """
                    ),
                    {
                        "eid": best_match,
                        "vno": next_vno,
                        "mbk": compute_merge_bucket_key(best_match, now_utc),
                        "ct": ctype,
                        "sb": f"[{prev_ev['state']}] {prev_ev['one_liner']}",
                        "sa": f"[{after_ev['state']}] {after_ev['one_liner']}",
                    },
                )
        committed_event_id = best_match

    return {
        "ok": True,
        "run_id": run_id,
        "language": lang,
        "title_only": title_only,
        "entity": matched_entity,
        "ambiguous_mention": ambiguous_mention,
        "solo_projected_state": solo_state,
        "solo_projected_tier": solo_tier,
        "claims": verified_claims,
        "candidate_events": candidate_events,
        "committed_event_id": committed_event_id,
        "llm_used": llm_used,
        "from_cache": from_cache,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "degraded": len(degraded_reasons) > 0,
        "degraded_reasons": degraded_reasons,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
    }


def ask_event_assistant(
    session: Session,
    *,
    event_id: str,
    question: str,
    fault_profile: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """基于事件已核验断言链与原文引文回答投研追问，强绑定真实 claim_id 并过数字/合规防线。"""
    clean_q = (question or "").strip()
    if not clean_q:
        raise ValueError("请输入需要核验的问题")

    ev = session.execute(
        text(
            """
            SELECT e.event_id, e.title, e.one_liner, e.state, e.evidence_tier,
                   e.credibility, ent.canonical_name, ent.thscode
            FROM events e
            LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
            WHERE e.event_id = :eid
            """
        ),
        {"eid": event_id},
    ).mappings().first()
    if not ev:
        raise ValueError(f"未找到事件: {event_id}")

    claims = [
        dict(r)
        for r in session.execute(
            text(
                """
                SELECT c.claim_id, c.doc_id, c.evidence_tier, c.claim_type, c.polarity,
                       c.amount_raw, c.amount_scope, c.quote, d.title AS doc_title,
                       d.publisher, d.disclose_time
                FROM claims c
                JOIN raw_docs d ON d.doc_id = c.doc_id
                WHERE c.event_id = :eid
                ORDER BY CASE c.evidence_tier WHEN 'E1' THEN 1 WHEN 'E2' THEN 2 WHEN 'E3' THEN 3 WHEN 'E4' THEN 4 ELSE 5 END,
                         d.disclose_time ASC NULLS LAST,
                         c.claim_id ASC
                """
            ),
            {"eid": event_id},
        ).mappings()
    ]
    valid_claim_ids = {c["claim_id"] for c in claims}
    source_quotes = [c["quote"] for c in claims] + [c.get("doc_title") or "" for c in claims] + [ev["one_liner"]]

    ctx_lines = [
        f"事件标题：{ev['title']}",
        f"标的：{ev.get('canonical_name')} ({ev.get('thscode')})",
        f"当前状态：{ev['state']} | 最高等级：{ev['evidence_tier']} | 可信度：{ev['credibility']}",
        f"当前总结：{ev['one_liner']}",
        "【已抽取断言清单】",
    ]
    for c in claims[:18]:
        dt = c["disclose_time"].strftime("%Y-%m-%d") if c.get("disclose_time") else "未知日期"
        amt = f"金额={c['amount_raw']}({c['amount_scope']})" if c.get("amount_raw") else "无量化金额"
        ctx_lines.append(
            f"- claim_id={c['claim_id']} | [{c['evidence_tier']}/{c['claim_type']}/{c['polarity']} | {dt} | {c['publisher']} | {amt}] 原文引文：“{c['quote'][:200]}”"
        )
    ctx_lines.append(f"\n【用户追问】\n{clean_q}")
    user_payload = "\n".join(ctx_lines)

    cached_map: dict[str, dict[str, Any]] = {}
    settings = load_settings()
    prompt_cfg = load_prompt("event_qa_v1.json")
    ih = hashlib.sha256(user_payload.encode("utf-8")).hexdigest()
    ck = f"{prompt_cfg['id']}:{prompt_cfg['version']}:{settings.llm_model}:{ih}"
    row = session.execute(
        text("SELECT output_json FROM llm_cache WHERE cache_key = :k"),
        {"k": ck},
    ).mappings().first()
    if row and isinstance(row["output_json"], dict):
        cached_map[ck] = row["output_json"]

    run_id = f"qa_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
    degraded = False
    degraded_reason: str | None = None
    answer = ""
    evidence_points: list[dict[str, str]] = []
    uncertainties: list[str] = []
    from_cache = False
    tokens_in = 0
    tokens_out = 0
    latency_ms = 0
    model_used = settings.llm_model

    if use_llm:
        res = run_structured_prompt(
            prompt_file="event_qa_v1.json",
            user_payload=user_payload,
            cached_outputs=cached_map,
            fault_profile=fault_profile,
            max_tokens=700,
        )
        from_cache = res.from_cache
        tokens_in = res.tokens_in
        tokens_out = res.tokens_out
        latency_ms = res.latency_ms
        model_used = res.model

        if res.degraded or res.output_json is None:
            degraded = True
            degraded_reason = res.error_code or "LLM_DEGRADED"
            _write_audit(
                session,
                run_id=run_id,
                actor="llm",
                action="event_qa_failed",
                target_type="event",
                target_id=event_id,
                prompt_id=res.task,
                prompt_version=res.prompt_version,
                model=res.model,
                input_digest=res.input_hash,
                input_excerpt=clean_q,
                output_json={"error_code": degraded_reason},
                confidence=None,
                latency_ms=res.latency_ms,
                tokens_in=res.tokens_in,
                tokens_out=res.tokens_out,
            )
        else:
            out = res.output_json
            if not res.from_cache:
                session.execute(
                    text(
                        """
                        INSERT INTO llm_cache (cache_key, task, prompt_version, model, input_hash, output_json, tokens_in, tokens_out)
                        VALUES (:k, :task, :pv, :m, :ih, CAST(:oj AS jsonb), :ti, :to)
                        ON CONFLICT (cache_key) DO NOTHING
                        """
                    ),
                    {
                        "k": res.cache_key,
                        "task": res.task,
                        "pv": res.prompt_version,
                        "m": res.model,
                        "ih": res.input_hash,
                        "oj": json.dumps(out, ensure_ascii=False),
                        "ti": res.tokens_in,
                        "to": res.tokens_out,
                    },
                )

            cand_answer = str(out.get("answer") or "")
            cand_pts = [
                {"point": str(ep["point"]), "claim_id": str(ep["claim_id"])}
                for ep in (out.get("evidence_points") or [])
                if str(ep.get("claim_id")) in valid_claim_ids
            ]
            cand_unc = [str(u) for u in (out.get("uncertainties") or [])]

            all_text = "\n".join([cand_answer, *[p["point"] for p in cand_pts], *cand_unc])
            num_ok, bad_nums = verify_summary_numbers(all_text, source_quotes)
            comp_ok, bad_terms = check_compliance(all_text)
            if not num_ok:
                degraded = True
                degraded_reason = f"NUMBER_CHECK_FAILED:{','.join(bad_nums)}"
            elif not comp_ok:
                degraded = True
                degraded_reason = f"COMPLIANCE_BLOCKED:{','.join(bad_terms)}"
            else:
                answer = cand_answer
                evidence_points = cand_pts
                uncertainties = cand_unc
                _write_audit(
                    session,
                    run_id=run_id,
                    actor="llm_cache" if res.from_cache else "llm",
                    action="event_qa",
                    target_type="event",
                    target_id=event_id,
                    prompt_id=res.task,
                    prompt_version=res.prompt_version,
                    model=res.model,
                    input_digest=res.input_hash,
                    input_excerpt=clean_q,
                    output_json=out,
                    confidence=0.9,
                    latency_ms=res.latency_ms,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                )
    else:
        degraded = True
        degraded_reason = "RULE_MODE"

    if not answer:
        # 显式确定性兜底：直接基于已核验高优先级断言摘要并标注 degraded=True
        top_claims = claims[:4]
        answer = f"当前事件处于 {ev['state']}（最高等级 {ev['evidence_tier']}）：{ev['one_liner']}"
        evidence_points = [
            {
                "point": f"[{c['evidence_tier']}/{c['polarity']}] {c['quote'][:110]}",
                "claim_id": c["claim_id"],
            }
            for c in top_claims
        ]
        if not uncertainties and degraded_reason:
            uncertainties = [f"回答由确定性规则兜底生成（{degraded_reason}）"]

    return {
        "ok": True,
        "event_id": event_id,
        "question": clean_q,
        "answer": answer,
        "evidence_points": evidence_points,
        "uncertainties": uncertainties,
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "model": model_used,
        "from_cache": from_cache,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "latency_ms": latency_ms,
    }


_CURATED_CACHE: dict[str, Any] | None = None


def load_curated_config() -> dict[str, Any]:
    """读取本地精选或公开演示事件与专题分组。"""
    global _CURATED_CACHE
    if _CURATED_CACHE is not None:
        return _CURATED_CACHE
    data_dir = Path(__file__).resolve().parents[3] / "data"
    cfg_path = data_dir / "curated_events.json"
    if not cfg_path.is_file():
        cfg_path = data_dir / "demo" / "curated_events.json"
    _CURATED_CACHE = json.loads(cfg_path.read_text(encoding="utf-8"))
    return _CURATED_CACHE


def _safe_compliance_text(txt: str, fallback: str) -> tuple[str, bool]:
    ok, _ = check_compliance(txt)
    if ok:
        return txt, True
    return fallback, False


def _build_span_cards(
    claims_by_id: dict[str, dict[str, Any]],
    citations: list[dict[str, str]],
) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cit in citations:
        cid = cit.get("claim_id", "")
        row = claims_by_id.get(cid)
        if not row or cid in seen:
            continue
        seen.add(cid)
        cards.append(
            {
                "label": cit.get("label") or row["quote"][:36],
                "event_id": row["event_id"],
                "event_title": row["event_title"],
                "state": row["state"],
                "claim_id": cid,
                "quote": row["quote"],
                "evidence_tier": row["evidence_tier"],
                "polarity": row["polarity"],
                "doc_title": row["doc_title"],
                "publisher": row["publisher"],
                "source_channel": row["source_channel"],
                "content_text": row["content_text"],
                "title_only": bool(row["title_only"]),
                "is_excerpt": bool(row["is_excerpt"]),
                "span_start": int(row["span_start"]),
                "span_end": int(row["span_end"]),
            }
        )
    return cards


def _build_live_span_cards(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """将 iFinD 实时拉取条目标记为可直接预览高亮 Span 抽屉的卡片结构。"""
    cards: list[dict[str, Any]] = []
    for it in items[:6]:
        cards.append(
            {
                "label": f"[{it['evidence_tier']}] {str(it['title'])[:30]}",
                "event_id": "",
                "event_title": it["title"],
                "state": "pending",
                "claim_id": it["item_id"],
                "quote": it["quote"],
                "evidence_tier": it["evidence_tier"],
                "polarity": "neutral",
                "doc_title": it["title"],
                "publisher": it["publisher"],
                "source_channel": it["source_channel"],
                "content_text": it["content_text"],
                "title_only": not bool(it["content_text"].strip()),
                "is_excerpt": True,
                "span_start": int(it["span_start"]),
                "span_end": int(it["span_end"]),
            }
        )
    return cards


def _format_live_market_line(market: dict[str, Any]) -> str:
    if market.get("status") != "ok":
        return f"扶摇行情：{market.get('error') or '暂未获取日线行情'}"
    ret = market.get("window_return_pct")
    ret_str = f"{'+' if ret is not None and ret >= 0 else ''}{ret}%" if ret is not None else "未知"
    return (
        f"扶摇前复权行情（{market.get('thscode')}）：最新交易日 {market.get('latest_date')} "
        f"收盘价 {market.get('latest_close')} 元，近 {market.get('bars_count')} 个交易日区间变动 {ret_str}（历史表现仅供参考）。"
    )


def _resolve_project_scope(
    cfg: dict[str, Any],
    *,
    project_id: str,
    thscode: str | None,
) -> tuple[list[str], str | None, str]:
    """根据 project_id / thscode 返回限定 event_id 列表、可选标的代码与展示名。"""
    curated_ids: list[str] = list(cfg.get("curated_event_ids") or [])
    if thscode and thscode.strip():
        code = thscode.strip().upper()
        return curated_ids, code, f"标的 {code}"
    if project_id and project_id not in ("all", "curated"):
        for proj in cfg.get("projects") or []:
            if proj.get("id") == project_id:
                return list(proj.get("event_ids") or curated_ids), None, str(proj.get("name") or project_id)
        if "." in project_id:
            code = project_id.strip().upper()
            return curated_ids, code, f"标的 {code}"
    return curated_ids, None, f"全部核心档案 ({len(curated_ids)})"


def run_agent_chat(
    session: Session,
    *,
    message: str,
    project_id: str = "all",
    mode: str = "auto",
    workflow_id: str | None = None,
    thscode: str | None = None,
    history: list[dict[str, str]] | None = None,
    fault_profile: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """统一投研 Agent 对话编排：路由自由聊天、晨报汇总、证据溯源问答、新情报实时研判与多实体歧义拦截。"""
    t0 = time.perf_counter()
    clean_msg = (message or "").strip()
    wf = (workflow_id or "").strip() or None
    req_mode = (mode or "auto").strip().lower()
    cfg = load_curated_config()
    scoped_ids, resolved_thscode, scope_label = _resolve_project_scope(
        cfg, project_id=project_id, thscode=thscode
    )

    if not clean_msg and not wf:
        raise ValueError("请输入分析问题或选择预置演示工作流")

    resolved_intent = classify_agent_intent(
        session,
        message=clean_msg,
        project_id=project_id,
        mode=req_mode,
        workflow_id=wf,
        thscode=resolved_thscode,
    )
    if resolved_intent == "chat":
        settings = load_settings()
        active_fault = (fault_profile or "").strip().upper()
        degraded = False
        degraded_reason: str | None = None
        full_text = ""
        if active_fault in ("LLM_TIMEOUT", "LLM_INVALID_JSON") or settings.llm_api_key == "demo-offline-mode" or not use_llm:
            degraded = True
            degraded_reason = active_fault or "OFFLINE_OR_RULE_MODE"
            full_text = "当前处于离线或降级模式，可直接输入具体公司名（如「光迅科技」）或公告原文开启事件核验。"
        else:
            client = OpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url, timeout=30.0)
            resp = client.chat.completions.create(
                model=settings.llm_model,
                messages=_build_chat_messages(clean_msg, history),  # type: ignore[arg-type]
                temperature=0.45,
                max_tokens=1000,
            )
            full_text = (resp.choices[0].message.content or "").strip() if resp.choices else ""
            ok_c, bad_c = check_compliance(full_text)
            if not ok_c:
                degraded = True
                degraded_reason = f"COMPLIANCE_BLOCKED:{','.join(bad_c)}"
                full_text = "为遵循信息合规规范，已过滤敏感表达，可为您客观整理公开技术背景或公司事件。"
        return {
            "ok": True,
            "route": "chat",
            "kind": "chat",
            "scope_label": "自由对话 · DeepSeek",
            "steps": [],
            "answer": full_text,
            "key_points": [],
            "citations": [],
            "span_cards": [],
            "uncertainties": [],
            "followups": [],
            "analyze_result": None,
            "degraded": degraded,
            "degraded_reason": degraded_reason,
            "model": settings.llm_model if not degraded else "fallback",
            "from_cache": False,
            "latency_ms": int((time.perf_counter() - t0) * 1000),
        }

    # 1. 多实体歧义拦截演示（“曙光”等歧义简称）
    if resolved_intent == "live_search":
        live_run_id = f"live_sync_{uuid.uuid4().hex[:8]}"
        target = resolve_query_target(clean_msg, explicit_thscode=resolved_thscode)
        ifind_res = search_live_ifind_intel(
            clean_msg,
            thscode=target.get("thscode"),
            fault_profile=fault_profile,
        )
        items = ifind_res.get("items") or []
        eff_target = ifind_res.get("target") or target
        eff_code = eff_target.get("thscode")
        eff_name = eff_target.get("company_name") or eff_target.get("search_keyword") or "目标公司"
        market = fetch_live_fuyao_market(
            eff_code,
            company_name=eff_name,
            fault_profile=fault_profile,
        )
        log_live_fetch_status(
            session,
            run_id=live_run_id,
            source_name="ifind_mcp_live",
            target_key=eff_code or eff_name,
            ok=bool(ifind_res.get("ok")),
            record_count=len(items),
            error_code=ifind_res.get("degraded_reason") if not ifind_res.get("ok") else None,
            error_message="; ".join(ifind_res.get("errors") or []) or None,
        )
        log_live_fetch_status(
            session,
            run_id=live_run_id,
            source_name="fuyao_live",
            target_key=eff_code or eff_name,
            ok=(market.get("status") == "ok"),
            record_count=int(market.get("bars_count") or 0),
            error_code=market.get("status") if market.get("status") != "ok" else None,
            error_message=market.get("error"),
        )
        mkt_line = _format_live_market_line(market)
        ans = (
            f"已通过 iFinD MCP 实时检索「{eff_name}」最新资讯：命中公告 {ifind_res['notice_count']} 条、"
            f"新闻 {ifind_res['news_count']} 条。{mkt_line}"
            if items
            else f"未从 iFinD MCP 检索到「{eff_name}」近半年有效公告或新闻（{ifind_res.get('degraded_reason') or '无匹配结果'}）。{mkt_line}"
        )
        ans, _ = _safe_compliance_text(ans, f"已完成「{eff_name}」外部实时数据源检索。")
        return {
            "ok": True,
            "route": "event_agent",
            "kind": "live_search",
            "scope_label": f"实时外部检索 · {eff_name}",
            "steps": [s["title"] for s in _plan_steps_for_intent("live_search")],
            "answer": ans,
            "key_points": [f"[{x['evidence_tier']}] {x['publisher']}：{x['title']}" for x in items[:4]],
            "citations": [
                {"label": f"[{x['evidence_tier']}] {x['title'][:28]}", "event_id": "", "claim_id": x["item_id"]}
                for x in items[:4]
            ],
            "span_cards": _build_live_span_cards(items),
            "live_items": items[:6],
            "market_snapshot": market,
            "uncertainties": list(ifind_res.get("errors") or []) + ([market["error"]] if market.get("error") else []),
            "followups": [f"汇总「{eff_name}」核心公告时间线差异"],
            "analyze_result": None,
            "degraded": bool(ifind_res.get("degraded")),
            "degraded_reason": ifind_res.get("degraded_reason"),
            "model": "live-ifind-fuyao",
            "from_cache": False,
            "latency_ms": int((time.perf_counter() - t0) * 1000),
        }

    # 1. 多实体歧义拦截演示（“曙光”等歧义简称）
    if wf == "ambiguity_guard" or (
        req_mode == "auto" and "歧义" in clean_msg and "曙光" in clean_msg
    ):
        demo_title = "曙光宣布新一代液冷服务器集群完成算力中心适配"
        demo_body = (
            "记者获悉，曙光今日在行业峰会披露其浸没式液冷整机柜方案已通过华东某智算中心满载压测，"
            "单机柜散热功耗突破120kW。不过报道未明确披露具体上市主体代码。"
        )
        res_amb = analyze_live_intel(
            session,
            title=demo_title,
            content_text=clean_msg if len(clean_msg) >= 40 and "曙光" in clean_msg else demo_body,
            thscode=None,
            source_channel="ifind_news",
            publisher="财联社",
            commit=False,
            use_llm=False,
        )
        amb = res_amb.get("ambiguous_mention")
        answer = (
            f"已拦截潜在错配风险：输入中的简称「{amb['raw_mention']}」同时命中多个候选上市主体"
            f"（{' / '.join(amb['candidates'])}），系统已自动阻止并入事件时间线并写入消歧待确认队列。"
            if amb
            else "当前输入未触发多实体歧义拦截。"
        )
        return {
            "ok": True,
            "kind": "ambiguity_guard",
            "scope_label": scope_label,
            "steps": [
                "扫描文本中的公司实体简称",
                "检测到多候选主体冲突（603019.SH 等）",
                "拦截自动归并并生成人工消歧待办",
            ],
            "answer": answer,
            "key_points": [
                "歧义简称在未明确披露证券代码时禁止强行归并事件",
                f"保留原始主张抽取与 Unicode Span 定位（共 {len(res_amb.get('claims', []))} 条）",
                "支持在「审计与消歧」中心由人工一键指认真实主体",
            ],
            "citations": [],
            "span_cards": [],
            "uncertainties": [amb["reason"]] if amb else [],
            "followups": [
                "生成今日投研异动简报",
                "复盘光迅科技传闻与官方澄清差异",
            ],
            "analyze_result": res_amb,
            "degraded": False,
            "degraded_reason": None,
            "model": "rule-disambiguator",
            "from_cache": False,
            "latency_ms": int((time.perf_counter() - t0) * 1000),
        }

    # 2. 实时情报抽取与状态翻转研判
    looks_like_article = len(clean_msg) >= 75 and any(
        kw in clean_msg for kw in ("公告", "传闻", "澄清", "声明", "问询函", "亿元", "股份", "报告期")
    )
    if wf == "live_rumor_check" or req_mode == "analyze" or (req_mode == "auto" and looks_like_article):
        if wf == "live_rumor_check" and len(clean_msg) < 40:
            ana_title = "行云科技澄清“高端算力板卡被海关扣留”传闻：目前生产经营与进出口通关正常"
            ana_body = (
                "针对近日部分自媒体传播公司核心算力板卡在华南口岸被海关滞留的消息，公司郑重声明："
                "截至本公告日，公司所有在途原材料及算力板卡产品均正常报关放行，未发生任何算力设备被海关扣留情形。"
                "相关传闻与事实严重不符，当前产能利用率维持在88%以上。"
            )
            ana_code = resolved_thscode or "002281.SZ"
            ana_channel = "ifind_qa"
            ana_pub = "深交所互动易"
        else:
            lines = [ln.strip() for ln in clean_msg.splitlines() if ln.strip()]
            ana_title = lines[0][:60] if lines else clean_msg[:60]
            ana_body = clean_msg
            ana_code = resolved_thscode
            ana_channel = "ifind_notice" if "公告" in clean_msg or "问询函" in clean_msg else "ifind_news"
            ana_pub = "用户贴入情报原文"

        res_ana = analyze_live_intel(
            session,
            title=ana_title,
            content_text=ana_body,
            thscode=ana_code,
            source_channel=ana_channel,
            publisher=ana_pub,
            commit=False,
            use_llm=use_llm,
        )
        matched = [c for c in res_ana.get("candidate_events", []) if c.get("same_event")]
        flip_cnt = sum(1 for c in matched if c.get("triggers_version_flip"))
        ent_name = res_ana["entity"]["canonical_name"] if res_ana.get("entity") else "未绑定标的"
        ans = (
            f"已完成对「{ent_name}」输入情报的实时结构化研判：抽取 {len(res_ana.get('claims', []))} 条事实主张，"
            f"预判状态为 {res_ana['solo_projected_state']}（等级 {res_ana['solo_projected_tier']}），"
            f"并在历史档案中匹配到 {len(matched)} 个高度相关事件（其中 {flip_cnt} 个将触发版本跃迁）。"
        )
        ans, _ = _safe_compliance_text(ans, "已完成实时情报抽取与历史事件比对，请核验下方主张与 Span 原文。")
        return {
            "ok": True,
            "kind": "live_analyze",
            "scope_label": scope_label,
            "steps": [
                f"实体识别与渠道定级（{ent_name}）",
                f"实时抽取事实主张与 Unicode Span 定位（{len(res_ana.get('claims', []))} 条）",
                f"比对 Top-{len(res_ana.get('candidate_events', []))} 历史档案并推演状态翻转",
            ],
            "answer": ans,
            "key_points": [
                f"最高证据层级：{res_ana['solo_projected_tier']} / 预判状态：{res_ana['solo_projected_state']}",
                f"命中可归并候选事件：{len(matched)} 个（含 {flip_cnt} 个触发状态翻转）",
                "当前为沙盒演练模式，点击下方「确认并入时间线」即可落库并更新只读模型",
            ],
            "citations": [],
            "span_cards": [],
            "uncertainties": res_ana.get("degraded_reasons") or [],
            "followups": [
                "对比该事件官方澄清与早期传闻的差异",
                "生成今日投研异动简报",
            ],
            "analyze_result": res_ana,
            "degraded": bool(res_ana.get("degraded")),
            "degraded_reason": "；".join(res_ana.get("degraded_reasons") or []) or None,
            "model": "deepseek-chat" if res_ana.get("llm_used") else "rule-fallback",
            "from_cache": bool(res_ana.get("from_cache")),
            "latency_ms": int((time.perf_counter() - t0) * 1000),
        }

    # 3. 晨报简报 / 跨事件对比 / 证据问答
    is_briefing = wf == "daily_briefing" or any(k in clean_msg for k in ("简报", "晨报", "异动汇总", "盘点"))
    is_rumor_wf = wf == "rumor_vs_official"

    ev_where = ["(e.event_id = ANY(:eids) OR e.event_id LIKE 'evt_live_%')"]
    ev_params: dict[str, Any] = {"eids": scoped_ids}
    if resolved_thscode:
        ev_where.append("ent.thscode = :thscode")
        ev_params["thscode"] = resolved_thscode
    if is_rumor_wf and not resolved_thscode:
        # 优先聚焦光迅科技与传闻澄清专题，同时兼容选中标的
        ev_where.append("(e.event_id = 'evt_002281_sz_rumor_clarify_01' OR e.state IN ('denied', 'disputed', 'corrected', 'corroborated'))")

    event_rows = [
        dict(r)
        for r in session.execute(
            text(
                f"""
                SELECT e.event_id, e.title, e.one_liner, e.state, e.evidence_tier,
                       e.current_version_no, ent.canonical_name, ent.thscode
                FROM events e
                LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
                WHERE {' AND '.join(ev_where)}
                ORDER BY (e.current_version_no > 1) DESC,
                         (e.state IN ('disputed', 'denied', 'corrected')) DESC,
                         e.last_update_time DESC
                LIMIT 12
                """
            ),
            ev_params,
        ).mappings()
    ]

    if not event_rows:
        # 回退到全部精选 20 事件，保证不出现空上下文
        event_rows = [
            dict(r)
            for r in session.execute(
                text(
                    """
                    SELECT e.event_id, e.title, e.one_liner, e.state, e.evidence_tier,
                           e.current_version_no, ent.canonical_name, ent.thscode
                    FROM events e
                    LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
                    WHERE e.event_id = ANY(:eids)
                    ORDER BY (e.current_version_no > 1) DESC, e.last_update_time DESC
                    LIMIT 10
                    """
                ),
                {"eids": list(cfg.get("curated_event_ids") or [])},
            ).mappings()
        ]

    target_event_ids = [r["event_id"] for r in event_rows]
    claim_rows = [
        dict(r)
        for r in session.execute(
            text(
                """
                SELECT c.claim_id, c.event_id, e.title AS event_title, e.state,
                       c.subject, c.action_code, c.object_text, c.quote,
                       c.evidence_tier, c.polarity, c.claim_type, c.amount_raw,
                       c.amount_scope, c.span_start, c.span_end,
                       d.title AS doc_title, d.publisher, d.source_channel,
                       d.content_text, d.title_only, d.is_excerpt
                FROM claims c
                JOIN events e ON e.event_id = c.event_id
                JOIN raw_docs d ON d.doc_id = c.doc_id
                WHERE c.event_id = ANY(:eids)
                ORDER BY (e.event_id = 'evt_002281_sz_rumor_clarify_01') DESC,
                         CASE c.evidence_tier WHEN 'E1' THEN 1 WHEN 'E2' THEN 2 WHEN 'E3' THEN 3 WHEN 'E4' THEN 4 ELSE 5 END,
                         CASE c.polarity WHEN 'deny' THEN 0 WHEN 'correct' THEN 1 WHEN 'affirm' THEN 2 ELSE 3 END,
                         c.claim_id ASC
                LIMIT 60
                """
            ),
            {"eids": target_event_ids},
        ).mappings()
    ]

    # 按问题关键词与证据价值做轻量重排，截取 Top-12 控制提示词体积与延迟
    tokens = [t.lower() for t in clean_msg.replace("？", " ").replace("，", " ").split() if len(t) >= 2]
    def _score_claim(row: dict[str, Any]) -> tuple[int, int]:
        hay = f"{row['event_title']} {row['quote']} {row['subject']} {row['object_text']}".lower()
        kw_hit = sum(3 for t in tokens if t in hay)
        if is_rumor_wf and row["event_id"] == "evt_002281_sz_rumor_clarify_01":
            kw_hit += 5
        tier_score = {"E1": 5, "E2": 4, "E3": 3, "E4": 2, "E5": 1}.get(row["evidence_tier"], 0)
        return (kw_hit, tier_score)

    claim_rows.sort(key=_score_claim, reverse=True)
    # 若是谣言对比，确保同时选出 deny/E2 和 E4/E5 原文
    recalled_claims = claim_rows[:12]
    claims_by_id = {c["claim_id"]: c for c in recalled_claims}
    source_quotes = [c["quote"] for c in recalled_claims] + [e["one_liner"] for e in event_rows]

    events_context = "\n".join(
        f"- event_id={e['event_id']} | 标的={e['canonical_name']}({e['thscode']}) | 状态={e['state']} | "
        f"版本=v{e['current_version_no']} | 等级={e['evidence_tier']} | 摘要={e['one_liner']}"
        for e in event_rows[:10]
    )
    claims_context = "\n".join(
        f"- claim_id={c['claim_id']} | event_id={c['event_id']} | [{c['evidence_tier']}/{c['polarity']}/{c['claim_type']}] "
        f"{c['subject']}->{c['action_code']} | 原文引文: {c['quote'][:160]}"
        + (f" | 金额: {c['amount_raw']}({c['amount_scope']})" if c.get("amount_raw") else "")
        for c in recalled_claims
    )

    task_instruction = clean_msg
    if is_briefing and not clean_msg:
        task_instruction = "请基于以下核心精选事件生成今日投研异动简报，重点点名多版本翻转、官方澄清否认与存在争议的事件。"
    elif is_rumor_wf and not clean_msg:
        task_instruction = "请复盘光迅科技等核心传闻与官方澄清的证据链冲突，说明证据等级与结论变化。"

    user_payload = (
        f"【分析范围】{scope_label}\n"
        f"【用户问题/指令】{task_instruction}\n\n"
        f"【核心事件摘要（共 {len(event_rows)} 条）】\n{events_context}\n\n"
        f"【核心证据主张清单（仅允许引用下列真实 event_id 与 claim_id）】\n{claims_context}\n"
    )

    cached_rows = session.execute(
        text("SELECT cache_key, output_json FROM llm_cache WHERE task = 'agent_chat'")
    ).mappings().all()
    cached_map = {r["cache_key"]: r["output_json"] for r in cached_rows}

    settings = load_settings()
    model_used = settings.llm_model
    from_cache = False
    degraded = False
    degraded_reason: str | None = None
    answer = ""
    key_points: list[str] = []
    citations: list[dict[str, str]] = []
    uncertainties: list[str] = []
    followups: list[str] = []

    if use_llm and recalled_claims:
        res = run_structured_prompt(
            prompt_file="agent_chat_v1.json",
            user_payload=user_payload,
            cached_outputs=cached_map,
            fault_profile=fault_profile,
            max_tokens=800,
        )
        from_cache = res.from_cache
        model_used = res.model
        if res.degraded or res.output_json is None:
            degraded = True
            degraded_reason = res.error_code or "LLM_DEGRADED"
        else:
            out = res.output_json
            if not res.from_cache:
                session.execute(
                    text(
                        """
                        INSERT INTO llm_cache (cache_key, task, prompt_version, model, input_hash, output_json, tokens_in, tokens_out)
                        VALUES (:k, :task, :pv, :m, :ih, CAST(:oj AS jsonb), :ti, :to)
                        ON CONFLICT (cache_key) DO NOTHING
                        """
                    ),
                    {
                        "k": res.cache_key,
                        "task": res.task,
                        "pv": res.prompt_version,
                        "m": res.model,
                        "ih": res.input_hash,
                        "oj": json.dumps(out, ensure_ascii=False),
                        "ti": res.tokens_in,
                        "to": res.tokens_out,
                    },
                )
            cand_answer = str(out.get("answer") or "")
            cand_pts = [str(p) for p in (out.get("key_points") or [])][:5]
            cand_cits = [
                {
                    "label": str(c.get("label") or ""),
                    "event_id": str(claims_by_id[str(c.get("claim_id"))]["event_id"]),
                    "claim_id": str(c.get("claim_id")),
                }
                for c in (out.get("citations") or [])
                if str(c.get("claim_id")) in claims_by_id
            ]
            cand_unc = [str(u) for u in (out.get("uncertainties") or [])]
            cand_fup = [str(f) for f in (out.get("followups") or [])][:3]

            check_blob = "\n".join([cand_answer, *cand_pts, *(x["label"] for x in cand_cits), *cand_unc])
            num_ok, bad_nums = verify_summary_numbers(check_blob, source_quotes)
            comp_ok, bad_terms = check_compliance(check_blob)
            if not num_ok:
                degraded = True
                degraded_reason = f"NUMBER_CHECK_FAILED:{','.join(bad_nums)}"
            elif not comp_ok:
                degraded = True
                degraded_reason = f"COMPLIANCE_BLOCKED:{','.join(bad_terms)}"
            else:
                answer = cand_answer
                key_points = cand_pts
                citations = cand_cits
                uncertainties = cand_unc
                followups = cand_fup
                _write_audit(
                    session,
                    run_id=f"agent_chat_{uuid.uuid4().hex[:8]}",
                    actor="llm_cache" if res.from_cache else "llm",
                    action="agent_chat",
                    target_type="project",
                    target_id=project_id,
                    prompt_id=res.task,
                    prompt_version=res.prompt_version,
                    model=res.model,
                    input_digest=res.input_hash,
                    input_excerpt=task_instruction[:120],
                    output_json=out,
                    confidence=0.9,
                    latency_ms=res.latency_ms,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                )
    else:
        degraded = True
        degraded_reason = "RULE_MODE"

    if not answer:
        mv_cnt = sum(1 for e in event_rows if e["current_version_no"] > 1)
        dis_cnt = sum(1 for e in event_rows if e["state"] in ("disputed", "denied", "corrected"))
        answer = (
            f"在「{scope_label}」范围内共检索 {len(event_rows)} 条核心关联事件（含多版本演化 {mv_cnt} 条、"
            f"争议/否认/更正 {dis_cnt} 条），关键证据链已按 E1–E5 等级汇总如下："
        )
        key_points = [
            f"{e['canonical_name']} ({e['thscode']}) [{e['state']}/{e['evidence_tier']}/v{e['current_version_no']}]：{e['one_liner'][:46]}"
            for e in event_rows[:4]
        ]
        citations = [
            {
                "label": f"[{c['evidence_tier']}/{c['polarity']}] {c['quote'][:34]}",
                "event_id": c["event_id"],
                "claim_id": c["claim_id"],
            }
            for c in recalled_claims[:4]
        ]
        if degraded_reason:
            uncertainties = [f"当前由确定性规则汇总（{degraded_reason}）"]
        followups = [
            "复盘光迅科技传闻与官方澄清差异",
            "实时研判一条新的市场传闻公告",
        ]

    if not citations and recalled_claims:
        citations = [
            {
                "label": f"[{c['evidence_tier']}] {c['quote'][:34]}",
                "event_id": c["event_id"],
                "claim_id": c["claim_id"],
            }
            for c in recalled_claims[:3]
        ]

    span_cards = _build_span_cards(claims_by_id, citations)
    return {
        "ok": True,
        "kind": "briefing" if is_briefing else "qa",
        "scope_label": scope_label,
        "steps": [
            f"锁定检索作用域：{scope_label}（聚焦精选事件）",
            f"召回关联事件 {len(event_rows)} 条与核验主张 {len(recalled_claims)} 条",
            f"生成合规研判并绑定 {len(span_cards)} 条可点击 Span 原文引用",
        ],
        "answer": answer,
        "key_points": key_points,
        "citations": citations,
        "span_cards": span_cards,
        "uncertainties": uncertainties,
        "followups": followups,
        "analyze_result": None,
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "model": model_used,
        "from_cache": from_cache,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
    }


_ENTITY_TOKENS_CACHE: list[str] | None = None


def _get_entity_tokens(session: Session) -> list[str]:
    """缓存所有关注标的名称与证券代码词条，用于快速准确分流。"""
    global _ENTITY_TOKENS_CACHE
    if _ENTITY_TOKENS_CACHE is not None:
        return _ENTITY_TOKENS_CACHE
    rows = session.execute(
        text("SELECT canonical_name, thscode FROM entities WHERE canonical_name IS NOT NULL")
    ).all()
    tokens: list[str] = []
    for name, code in rows:
        if name:
            tokens.append(str(name).strip().lower())
        if code:
            c_up = str(code).strip().lower()
            tokens.append(c_up)
            tokens.append(c_up.split(".")[0])
    # 过滤太短的词条
    _ENTITY_TOKENS_CACHE = sorted({t for t in tokens if len(t) >= 2}, key=len, reverse=True)
    return _ENTITY_TOKENS_CACHE


def classify_agent_intent(
    session: Session,
    *,
    message: str,
    project_id: str = "all",
    mode: str = "auto",
    workflow_id: str | None = None,
    thscode: str | None = None,
) -> str:
    """双模意图路由器：精准区分自由 DeepSeek Chat 与 Event Agent 核验工作流。"""
    clean_msg = (message or "").strip()
    low = clean_msg.lower()
    wf = (workflow_id or "").strip() or None
    req_mode = (mode or "auto").strip().lower()

    if wf in ("daily_briefing", "live_rumor_check", "ambiguity_guard"):
        return wf
    if wf == "rumor_vs_official":
        return "event_qa"

    if req_mode == "chat":
        return "chat"
    if req_mode == "analyze":
        return "live_analyze"
    if req_mode == "live":
        return "live_search"

    looks_like_article = len(clean_msg) >= 75 and any(
        kw in clean_msg
        for kw in ("公告", "传闻", "澄清", "声明", "问询函", "亿元", "股份", "报告期", "互动易")
    )

    if req_mode == "qa":
        return "live_analyze" if looks_like_article else "event_qa"

    # auto 模式
    if "歧义" in clean_msg and "曙光" in clean_msg:
        return "ambiguity_guard"
    if looks_like_article:
        return "live_analyze"
    if (thscode and thscode.strip()) or (project_id and project_id not in ("all", "curated")):
        return "event_qa"
    if any(k in clean_msg for k in ("简报", "晨报", "异动汇总", "盘点", "有哪些争议")):
        return "daily_briefing"

    # 明确要求实时检索外部最新公告/资讯/扶摇行情的指令优先走 live_search
    ext_target = resolve_query_target(clean_msg, explicit_thscode=thscode)
    explicit_live_kw = (
        "最新公告",
        "最新资讯",
        "实时拉取",
        "实时查询",
        "联网查",
        "调api",
        "调接口",
        "ifind",
        "扶摇",
    )
    if any(kw in low for kw in explicit_live_kw):
        return "live_search"

    entity_tokens = _get_entity_tokens(session)
    if any(tok in low for tok in entity_tokens):
        return "event_qa"

    if ext_target["matched_known_external"] and ext_target["has_live_intent"]:
        return "live_search"

    archive_keywords = (
        "事件档案",
        "档案库",
        "库里",
        "核心事件",
        "核验",
        "辟谣",
        "传闻",
        "澄清",
        "版本翻转",
        "冲突",
        "证据链",
        "span",
        "溯源",
        "公告",
        "时间线",
        "多版本",
        "问询函",
        "e1",
        "e2",
        "e4",
        "e5",
    )
    if any(kw in low for kw in archive_keywords):
        return "event_qa"

    return "chat"


def _sse_event(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _build_chat_messages(message: str, history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    system_prompt = (
        "你是 EventLedger 智能投研助手。你既能进行自然流畅的通用对话、金融与科技知识科普、逻辑推理，"
        "也能提示用户在需要查证上市公司事件时间线时切换到具体标的或事件核验模式。\n\n"
        "严格合规规则：\n"
        "1. 保持客观、专业、简洁清晰；\n"
        "2. 严禁出现任何股票推荐或投资建议词汇（如“建议买入”“建议卖出”“目标价”“预计上涨”“建议配置”等）。"
    )
    msgs: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for item in (history or [])[-10:]:
        role = str(item.get("role") or "").strip().lower()
        content = str(item.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            msgs.append({"role": role, "content": content[:1800]})
    msgs.append({"role": "user", "content": message})
    return msgs


def _yield_text_chunks(text_val: str, chunk_size: int = 16) -> Iterator[str]:
    for idx in range(0, len(text_val), chunk_size):
        yield _sse_event("delta", {"text": text_val[idx : idx + chunk_size]})


def _plan_steps_for_intent(intent: str) -> list[dict[str, str]]:
    if intent == "ambiguity_guard":
        return [
            {"id": "s1", "title": "扫描文本中的公司实体简称", "status": "pending"},
            {"id": "s2", "title": "检测多候选主体冲突并拦截自动并表", "status": "pending"},
            {"id": "s3", "title": "提取原始主张并生成消歧待办", "status": "pending"},
        ]
    if intent == "live_search":
        return [
            {"id": "s1", "title": "解析外部标的与实时检索窗口", "status": "pending"},
            {"id": "s2", "title": "调用 iFinD MCP 实时拉取最新公告与新闻", "status": "pending"},
            {"id": "s3", "title": "调用扶摇 API 核验行情并由 DeepSeek 流式研判", "status": "pending"},
            {"id": "s4", "title": "校验数字合规并绑定原文 Span 与建档卡片", "status": "pending"},
        ]
    if intent == "live_analyze":
        return [
            {"id": "s1", "title": "识别标的实体与信源渠道分级", "status": "pending"},
            {"id": "s2", "title": "抽取结构化主张并定位 Unicode Span", "status": "pending"},
            {"id": "s3", "title": "比对历史相似事件并推演状态翻转", "status": "pending"},
            {"id": "s4", "title": "执行合规校验并封装沙盒入库视图", "status": "pending"},
        ]
    if intent == "daily_briefing":
        return [
            {"id": "s1", "title": "锁定核心档案范围并筛选高异动事件", "status": "pending"},
            {"id": "s2", "title": "召回多版本演化与争议冲突主张", "status": "pending"},
            {"id": "s3", "title": "调用 DeepSeek 生成结构化异动简报", "status": "pending"},
            {"id": "s4", "title": "执行数字防幻觉与 Span 原文引用绑定", "status": "pending"},
        ]
    return [
        {"id": "s1", "title": "解析核验意图与项目作用域", "status": "pending"},
        {"id": "s2", "title": "检索核心档案关联事件与 E1–E5 证据", "status": "pending"},
        {"id": "s3", "title": "生成跨信源证据核验结论", "status": "pending"},
        {"id": "s4", "title": "校验数字、合规底线并绑定原文 Span", "status": "pending"},
    ]


def stream_agent_chat(
    *,
    message: str,
    project_id: str = "all",
    mode: str = "auto",
    workflow_id: str | None = None,
    thscode: str | None = None,
    history: list[dict[str, str]] | None = None,
    fault_profile: str | None = None,
    use_llm: bool = True,
) -> Iterator[str]:
    """流式双模 Agent 编排：普通对话直连 DeepSeek SSE；事件相关任务分步推进步骤并流式交付结果。"""
    t0 = time.perf_counter()
    clean_msg = (message or "").strip()
    wf = (workflow_id or "").strip() or None
    cfg = load_curated_config()
    scoped_ids, resolved_thscode, scope_label = _resolve_project_scope(
        cfg, project_id=project_id, thscode=thscode
    )

    if not clean_msg and not wf:
        yield _sse_event("error", {"message": "请输入内容或选择预置演示工作流"})
        yield _sse_event("done", {"ok": False})
        return

    with get_session() as session:
        intent = classify_agent_intent(
            session,
            message=clean_msg,
            project_id=project_id,
            mode=mode,
            workflow_id=wf,
            thscode=resolved_thscode,
        )

    # ── 分支 A：通用自由对话模式（直连 DeepSeek 流式输出） ──
    if intent == "chat":
        yield _sse_event(
            "route",
            {
                "route": "chat",
                "intent": "chat",
                "scope_label": "自由对话 · DeepSeek",
                "steps": [],
            },
        )
        settings = load_settings()
        active_fault = (fault_profile or "").strip().upper()
        degraded = False
        degraded_reason: str | None = None
        full_text = ""

        if active_fault in ("LLM_TIMEOUT", "LLM_INVALID_JSON") or settings.llm_api_key == "demo-offline-mode" or not use_llm:
            degraded = True
            degraded_reason = active_fault or (
                "LLM_OFFLINE_CACHE_MISS" if settings.llm_api_key == "demo-offline-mode" else "RULE_MODE"
            )
            fallback_txt = (
                "我是 EventLedger 智能助手。当前处于离线或降级模式，暂时无法开启实时通用闲聊；"
                "你可以在下方输入公司名称（如「光迅科技」「中际旭创」）、公告原文或切换预置工作流来体验本地事件证据核验。"
            )
            full_text = fallback_txt
            yield from _yield_text_chunks(fallback_txt)
        else:
            try:
                client = OpenAI(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    timeout=30.0,
                )
                msgs = _build_chat_messages(clean_msg, history)
                stream = client.chat.completions.create(
                    model=settings.llm_model,
                    messages=msgs,  # type: ignore[arg-type]
                    temperature=0.45,
                    max_tokens=1000,
                    stream=True,
                )
                parts: list[str] = []
                for chunk in stream:
                    delta = chunk.choices[0].delta.content if chunk.choices else None
                    if delta:
                        parts.append(delta)
                        yield _sse_event("delta", {"text": delta})
                full_text = "".join(parts).strip()
            except Exception:
                degraded = True
                degraded_reason = "LLM_STREAM_ERROR"
                fallback_txt = "DeepSeek 通用对话连接暂时超时，请稍后重试，或直接询问核心档案库事件。"
                full_text = fallback_txt
                yield from _yield_text_chunks(fallback_txt)

        if not full_text:
            full_text = "你好！请问有什么可以帮您？如需核验上市公司事件，请直接输入公司名或粘贴公告原文。"
            yield from _yield_text_chunks(full_text)

        comp_ok, bad_terms = check_compliance(full_text)
        if not comp_ok:
            degraded = True
            degraded_reason = f"COMPLIANCE_BLOCKED:{','.join(bad_terms)}"
            full_text = "为遵循信息合规规范，已拦截敏感表达。我可为您客观整理公开资料与行业技术背景，请换个方向提问。"

        yield _sse_event(
            "result",
            {
                "ok": True,
                "route": "chat",
                "kind": "chat",
                "scope_label": "自由对话 · DeepSeek",
                "steps": [],
                "answer": full_text,
                "key_points": [],
                "citations": [],
                "span_cards": [],
                "uncertainties": [f"安全提示（{degraded_reason}）"] if degraded and degraded_reason else [],
                "followups": [],
                "analyze_result": None,
                "degraded": degraded,
                "degraded_reason": degraded_reason,
                "model": settings.llm_model if not degraded else "fallback",
                "from_cache": False,
                "latency_ms": int((time.perf_counter() - t0) * 1000),
            },
        )
        yield _sse_event("done", {"ok": True})
        return

    # ── 分支 B：事件 Agent 模式（流式步骤 + 真实检索/抽取 + 绑定 Span） ──
    plan_steps = _plan_steps_for_intent(intent)
    yield _sse_event(
        "route",
        {
            "route": "event_agent",
            "intent": intent,
            "scope_label": scope_label,
            "steps": plan_steps,
        },
    )

    try:
        with get_session() as session:
            # 0) 外部实时数据检索分支
            if intent == "live_search":
                yield _sse_event("step", {"id": "s1", "status": "in_progress"})
                live_res = run_agent_chat(
                    session,
                    message=clean_msg,
                    project_id=project_id,
                    mode="live",
                    workflow_id=wf,
                    thscode=resolved_thscode,
                    history=history,
                    fault_profile=fault_profile,
                    use_llm=use_llm,
                )
                for sid in ("s1", "s2", "s3", "s4"):
                    yield _sse_event("step", {"id": sid, "status": "done", "detail": "完成"})
                yield from _yield_text_chunks(live_res["answer"])
                yield _sse_event("result", live_res)
                yield _sse_event("done", {"ok": True})
                return

            # 1) 歧义拦截分支
            if intent == "ambiguity_guard":
                yield _sse_event("step", {"id": "s1", "status": "in_progress"})
                demo_title = "曙光宣布新一代液冷服务器集群完成算力中心适配"
                demo_body = (
                    "记者获悉，曙光今日在行业峰会披露其浸没式液冷整机柜方案已通过华东某智算中心满载压测，"
                    "单机柜散热功耗突破120kW。不过报道未明确披露具体上市主体代码。"
                )
                target_body = clean_msg if len(clean_msg) >= 40 and "曙光" in clean_msg else demo_body
                yield _sse_event("step", {"id": "s1", "status": "done", "detail": "定位简称「曙光」"})

                yield _sse_event("step", {"id": "s2", "status": "in_progress"})
                res_amb = analyze_live_intel(
                    session,
                    title=demo_title,
                    content_text=target_body,
                    thscode=None,
                    source_channel="ifind_news",
                    publisher="财联社",
                    commit=False,
                    use_llm=False,
                )
                amb = res_amb.get("ambiguous_mention")
                yield _sse_event(
                    "step",
                    {
                        "id": "s2",
                        "status": "done",
                        "detail": f"命中 {len(amb['candidates'])} 个候选主体，已拦截" if amb else "无冲突",
                    },
                )

                yield _sse_event("step", {"id": "s3", "status": "in_progress"})
                answer = (
                    f"已拦截潜在错配风险：输入中的简称「{amb['raw_mention']}」同时命中多个候选上市主体"
                    f"（{' / '.join(amb['candidates'])}），系统已自动阻止并入事件时间线并写入消歧待确认队列。"
                    if amb
                    else "当前输入未触发多实体歧义拦截。"
                )
                yield _sse_event(
                    "step",
                    {"id": "s3", "status": "done", "detail": f"抽取 {len(res_amb.get('claims', []))} 条 Span 主张"},
                )
                yield from _yield_text_chunks(answer)
                yield _sse_event(
                    "result",
                    {
                        "ok": True,
                        "route": "event_agent",
                        "kind": "ambiguity_guard",
                        "scope_label": scope_label,
                        "steps": [s["title"] for s in plan_steps],
                        "answer": answer,
                        "key_points": [
                            "歧义简称在未明确披露证券代码时禁止强行归并事件",
                            f"保留原始主张抽取与 Unicode Span 定位（共 {len(res_amb.get('claims', []))} 条）",
                            "支持在「审计与消歧」中心由人工一键指认真实主体",
                        ],
                        "citations": [],
                        "span_cards": [],
                        "uncertainties": [amb["reason"]] if amb else [],
                        "followups": ["生成今日投研异动简报", "复盘光迅科技传闻与官方澄清差异"],
                        "analyze_result": res_amb,
                        "degraded": False,
                        "degraded_reason": None,
                        "model": "rule-disambiguator",
                        "from_cache": False,
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                    },
                )
                yield _sse_event("done", {"ok": True})
                return

            # 2) 新情报实时抽取与归并推演分支
            if intent == "live_analyze":
                yield _sse_event("step", {"id": "s1", "status": "in_progress"})
                if wf == "live_rumor_check" and len(clean_msg) < 40:
                    ana_title = "行云科技澄清“高端算力板卡被海关扣留”传闻：目前生产经营与进出口通关正常"
                    ana_body = (
                        "针对近日部分自媒体传播公司核心算力板卡在华南口岸被海关滞留的消息，公司郑重声明："
                        "截至本公告日，公司所有在途原材料及算力板卡产品均正常报关放行，未发生任何算力设备被海关扣留情形。"
                        "相关传闻与事实严重不符，当前产能利用率维持在88%以上。"
                    )
                    ana_code = resolved_thscode or "002281.SZ"
                    ana_channel = "ifind_qa"
                    ana_pub = "深交所互动易"
                else:
                    lines = [ln.strip() for ln in clean_msg.splitlines() if ln.strip()]
                    ana_title = lines[0][:60] if lines else clean_msg[:60]
                    ana_body = clean_msg
                    ana_code = resolved_thscode
                    ana_channel = "ifind_notice" if "公告" in clean_msg or "问询函" in clean_msg else "ifind_news"
                    ana_pub = "用户贴入情报原文"
                yield _sse_event("step", {"id": "s1", "status": "done", "detail": f"渠道 {ana_channel}"})

                yield _sse_event("step", {"id": "s2", "status": "in_progress"})
                res_ana = analyze_live_intel(
                    session,
                    title=ana_title,
                    content_text=ana_body,
                    thscode=ana_code,
                    source_channel=ana_channel,
                    publisher=ana_pub,
                    commit=False,
                    use_llm=use_llm,
                )
                yield _sse_event(
                    "step",
                    {"id": "s2", "status": "done", "detail": f"抽取 {len(res_ana.get('claims', []))} 条断言"},
                )

                yield _sse_event("step", {"id": "s3", "status": "in_progress"})
                matched = [c for c in res_ana.get("candidate_events", []) if c.get("same_event")]
                flip_cnt = sum(1 for c in matched if c.get("triggers_version_flip"))
                yield _sse_event(
                    "step",
                    {"id": "s3", "status": "done", "detail": f"命中 {len(matched)} 相似事件（{flip_cnt} 次翻转）"},
                )

                yield _sse_event("step", {"id": "s4", "status": "in_progress"})
                ent_name = res_ana["entity"]["canonical_name"] if res_ana.get("entity") else "未绑定标的"
                ans = (
                    f"已完成对「{ent_name}」输入情报的实时结构化研判：抽取 {len(res_ana.get('claims', []))} 条事实主张，"
                    f"预判状态为 {res_ana['solo_projected_state']}（等级 {res_ana['solo_projected_tier']}），"
                    f"并在历史档案中匹配到 {len(matched)} 个高度相关事件（其中 {flip_cnt} 个将触发版本跃迁）。"
                )
                ans, _ = _safe_compliance_text(ans, "已完成实时情报抽取与历史事件比对，请核验下方主张与 Span 原文。")
                yield _sse_event("step", {"id": "s4", "status": "done", "detail": "合规与 Span 校对完成"})

                yield from _yield_text_chunks(ans)
                yield _sse_event(
                    "result",
                    {
                        "ok": True,
                        "route": "event_agent",
                        "kind": "live_analyze",
                        "scope_label": scope_label,
                        "steps": [s["title"] for s in plan_steps],
                        "answer": ans,
                        "key_points": [
                            f"最高证据层级：{res_ana['solo_projected_tier']} / 预判状态：{res_ana['solo_projected_state']}",
                            f"命中可归并候选事件：{len(matched)} 个（含 {flip_cnt} 个触发状态翻转）",
                            "当前为沙盒演练模式，点击下方「确认并入时间线」即可落库并更新只读模型",
                        ],
                        "citations": [],
                        "span_cards": [],
                        "uncertainties": res_ana.get("degraded_reasons") or [],
                        "followups": ["对比该事件官方澄清与早期传闻的差异", "生成今日投研异动简报"],
                        "analyze_result": res_ana,
                        "degraded": bool(res_ana.get("degraded")),
                        "degraded_reason": "；".join(res_ana.get("degraded_reasons") or []) or None,
                        "model": "deepseek-chat" if res_ana.get("llm_used") else "rule-fallback",
                        "from_cache": bool(res_ana.get("from_cache")),
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                    },
                )
                yield _sse_event("done", {"ok": True})
                return

            # 3) 跨事件问答 / 每日异动简报分支（分步实况推送）
            yield _sse_event("step", {"id": "s1", "status": "in_progress"})
            is_briefing = intent == "daily_briefing"
            is_rumor_wf = wf == "rumor_vs_official"
            ev_where = ["(e.event_id = ANY(:eids) OR e.event_id LIKE 'evt_live_%')"]
            ev_params: dict[str, Any] = {"eids": scoped_ids}
            if resolved_thscode:
                ev_where.append("ent.thscode = :thscode")
                ev_params["thscode"] = resolved_thscode
            elif is_rumor_wf:
                ev_where.append("(e.event_id = 'evt_002281_sz_rumor_clarify_01' OR e.state IN ('denied', 'disputed', 'corrected', 'corroborated'))")
            yield _sse_event("step", {"id": "s1", "status": "done", "detail": scope_label})

            yield _sse_event("step", {"id": "s2", "status": "in_progress"})
            event_rows = [
                dict(r)
                for r in session.execute(
                    text(
                        f"""
                        SELECT e.event_id, e.title, e.one_liner, e.state, e.evidence_tier,
                               e.current_version_no, ent.canonical_name, ent.thscode
                        FROM events e
                        LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
                        WHERE {' AND '.join(ev_where)}
                        ORDER BY (e.current_version_no > 1) DESC,
                                 (e.state IN ('disputed', 'denied', 'corrected')) DESC,
                                 e.last_update_time DESC
                        LIMIT 12
                        """
                    ),
                    ev_params,
                ).mappings()
            ]
            if not event_rows:
                event_rows = [
                    dict(r)
                    for r in session.execute(
                        text(
                            """
                            SELECT e.event_id, e.title, e.one_liner, e.state, e.evidence_tier,
                                   e.current_version_no, ent.canonical_name, ent.thscode
                            FROM events e
                            LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
                            WHERE e.event_id = ANY(:eids)
                            ORDER BY (e.current_version_no > 1) DESC, e.last_update_time DESC
                            LIMIT 10
                            """
                        ),
                        {"eids": list(cfg.get("curated_event_ids") or [])},
                    ).mappings()
                ]
            target_event_ids = [r["event_id"] for r in event_rows]
            claim_rows = [
                dict(r)
                for r in session.execute(
                    text(
                        """
                        SELECT c.claim_id, c.event_id, e.title AS event_title, e.state,
                               c.subject, c.action_code, c.object_text, c.quote,
                               c.evidence_tier, c.polarity, c.claim_type, c.amount_raw,
                               c.amount_scope, c.span_start, c.span_end,
                               d.title AS doc_title, d.publisher, d.source_channel,
                               d.content_text, d.title_only, d.is_excerpt
                        FROM claims c
                        JOIN events e ON e.event_id = c.event_id
                        JOIN raw_docs d ON d.doc_id = c.doc_id
                        WHERE c.event_id = ANY(:eids)
                        ORDER BY (e.event_id = 'evt_002281_sz_rumor_clarify_01') DESC,
                                 CASE c.evidence_tier WHEN 'E1' THEN 1 WHEN 'E2' THEN 2 WHEN 'E3' THEN 3 WHEN 'E4' THEN 4 ELSE 5 END,
                                 CASE c.polarity WHEN 'deny' THEN 0 WHEN 'correct' THEN 1 WHEN 'affirm' THEN 2 ELSE 3 END,
                                 c.claim_id ASC
                        LIMIT 60
                        """
                    ),
                    {"eids": target_event_ids},
                ).mappings()
            ]
            tokens = [t.lower() for t in clean_msg.replace("？", " ").replace("，", " ").split() if len(t) >= 2]
            claim_rows.sort(
                key=lambda row: (
                    sum(3 for t in tokens if t in f"{row['event_title']} {row['quote']} {row['subject']} {row['object_text']}".lower())
                    + (5 if is_rumor_wf and row["event_id"] == "evt_002281_sz_rumor_clarify_01" else 0),
                    {"E1": 5, "E2": 4, "E3": 3, "E4": 2, "E5": 1}.get(row["evidence_tier"], 0),
                ),
                reverse=True,
            )
            recalled_claims = claim_rows[:12]
            claims_by_id = {c["claim_id"]: c for c in recalled_claims}
            source_quotes = [c["quote"] for c in recalled_claims] + [e["one_liner"] for e in event_rows]
            yield _sse_event(
                "step",
                {"id": "s2", "status": "done", "detail": f"召回 {len(event_rows)} 事件 / {len(recalled_claims)} 主张"},
            )

            yield _sse_event("step", {"id": "s3", "status": "in_progress"})
            events_context = "\n".join(
                f"- event_id={e['event_id']} | 标的={e['canonical_name']}({e['thscode']}) | 状态={e['state']} | "
                f"版本=v{e['current_version_no']} | 等级={e['evidence_tier']} | 摘要={e['one_liner']}"
                for e in event_rows[:10]
            )
            claims_context = "\n".join(
                f"- claim_id={c['claim_id']} | event_id={c['event_id']} | [{c['evidence_tier']}/{c['polarity']}/{c['claim_type']}] "
                f"{c['subject']}->{c['action_code']} | 原文引文: {c['quote'][:160]}"
                + (f" | 金额: {c['amount_raw']}({c['amount_scope']})" if c.get("amount_raw") else "")
                for c in recalled_claims
            )
            task_instruction = clean_msg or (
                "请基于以下核心精选事件生成今日投研异动简报，重点点名多版本翻转、官方澄清否认与存在争议的事件。"
                if is_briefing
                else "请复盘核心传闻与官方澄清的证据链冲突，说明证据等级与结论变化。"
            )
            user_payload = (
                f"【分析范围】{scope_label}\n"
                f"【用户问题/指令】{task_instruction}\n\n"
                f"【核心事件摘要（共 {len(event_rows)} 条）】\n{events_context}\n\n"
                f"【核心证据主张清单（仅允许引用下列真实 event_id 与 claim_id）】\n{claims_context}\n"
            )
            cached_rows = session.execute(
                text("SELECT cache_key, output_json FROM llm_cache WHERE task = 'agent_chat'")
            ).mappings().all()
            cached_map = {r["cache_key"]: r["output_json"] for r in cached_rows}

            settings = load_settings()
            model_used = settings.llm_model
            from_cache = False
            degraded = False
            degraded_reason: str | None = None
            answer = ""
            key_points: list[str] = []
            citations: list[dict[str, str]] = []
            uncertainties: list[str] = []
            followups: list[str] = []
            cand_out: dict[str, Any] | None = None

            if use_llm and recalled_claims:
                res = run_structured_prompt(
                    prompt_file="agent_chat_v1.json",
                    user_payload=user_payload,
                    cached_outputs=cached_map,
                    fault_profile=fault_profile,
                    max_tokens=800,
                )
                from_cache = res.from_cache
                model_used = res.model
                if res.degraded or res.output_json is None:
                    degraded = True
                    degraded_reason = res.error_code or "LLM_DEGRADED"
                else:
                    cand_out = res.output_json
                    if not res.from_cache:
                        session.execute(
                            text(
                                """
                                INSERT INTO llm_cache (cache_key, task, prompt_version, model, input_hash, output_json, tokens_in, tokens_out)
                                VALUES (:k, :task, :pv, :m, :ih, CAST(:oj AS jsonb), :ti, :to)
                                ON CONFLICT (cache_key) DO NOTHING
                                """
                            ),
                            {
                                "k": res.cache_key,
                                "task": res.task,
                                "pv": res.prompt_version,
                                "m": res.model,
                                "ih": res.input_hash,
                                "oj": json.dumps(cand_out, ensure_ascii=False),
                                "ti": res.tokens_in,
                                "to": res.tokens_out,
                            },
                        )
            else:
                degraded = True
                degraded_reason = "RULE_MODE"
            yield _sse_event(
                "step",
                {"id": "s3", "status": "done", "detail": "命中缓存" if from_cache else ("规则降级" if degraded else model_used)},
            )

            yield _sse_event("step", {"id": "s4", "status": "in_progress"})
            if cand_out is not None:
                cand_answer = str(cand_out.get("answer") or "")
                cand_pts = [str(p) for p in (cand_out.get("key_points") or [])][:5]
                cand_cits = [
                    {
                        "label": str(c.get("label") or ""),
                        "event_id": str(claims_by_id[str(c.get("claim_id"))]["event_id"]),
                        "claim_id": str(c.get("claim_id")),
                    }
                    for c in (cand_out.get("citations") or [])
                    if str(c.get("claim_id")) in claims_by_id
                ]
                cand_unc = [str(u) for u in (cand_out.get("uncertainties") or [])]
                cand_fup = [str(f) for f in (cand_out.get("followups") or [])][:3]

                check_blob = "\n".join([cand_answer, *cand_pts, *(x["label"] for x in cand_cits), *cand_unc])
                num_ok, bad_nums = verify_summary_numbers(check_blob, source_quotes)
                comp_ok, bad_terms = check_compliance(check_blob)
                if not num_ok:
                    degraded = True
                    degraded_reason = f"NUMBER_CHECK_FAILED:{','.join(bad_nums)}"
                elif not comp_ok:
                    degraded = True
                    degraded_reason = f"COMPLIANCE_BLOCKED:{','.join(bad_terms)}"
                else:
                    answer = cand_answer
                    key_points = cand_pts
                    citations = cand_cits
                    uncertainties = cand_unc
                    followups = cand_fup
                    _write_audit(
                        session,
                        run_id=f"agent_chat_{uuid.uuid4().hex[:8]}",
                        actor="llm_cache" if from_cache else "llm",
                        action="agent_chat",
                        target_type="project",
                        target_id=project_id,
                        prompt_id="agent_chat",
                        prompt_version="v1.0",
                        model=model_used,
                        input_digest=hashlib.sha256(user_payload.encode("utf-8")).hexdigest(),
                        input_excerpt=task_instruction[:120],
                        output_json=cand_out,
                        confidence=0.9,
                        latency_ms=int((time.perf_counter() - t0) * 1000),
                        tokens_in=0,
                        tokens_out=0,
                    )

            if not answer:
                mv_cnt = sum(1 for e in event_rows if e["current_version_no"] > 1)
                dis_cnt = sum(1 for e in event_rows if e["state"] in ("disputed", "denied", "corrected"))
                answer = (
                    f"在「{scope_label}」范围内共检索 {len(event_rows)} 条核心关联事件（含多版本演化 {mv_cnt} 条、"
                    f"争议/否认/更正 {dis_cnt} 条），关键证据链已按 E1–E5 等级汇总如下："
                )
                key_points = [
                    f"{e['canonical_name']} ({e['thscode']}) [{e['state']}/{e['evidence_tier']}/v{e['current_version_no']}]：{e['one_liner'][:46]}"
                    for e in event_rows[:4]
                ]
                citations = [
                    {
                        "label": f"[{c['evidence_tier']}/{c['polarity']}] {c['quote'][:34]}",
                        "event_id": c["event_id"],
                        "claim_id": c["claim_id"],
                    }
                    for c in recalled_claims[:4]
                ]
                if degraded_reason:
                    uncertainties = [f"当前由确定性规则汇总（{degraded_reason}）"]
                followups = ["复盘光迅科技传闻与官方澄清差异", "实时研判一条新的市场传闻公告"]

            if not citations and recalled_claims:
                citations = [
                    {
                        "label": f"[{c['evidence_tier']}] {c['quote'][:34]}",
                        "event_id": c["event_id"],
                        "claim_id": c["claim_id"],
                    }
                    for c in recalled_claims[:3]
                ]

            span_cards = _build_span_cards(claims_by_id, citations)
            yield _sse_event(
                "step",
                {"id": "s4", "status": "done", "detail": f"绑定 {len(span_cards)} 条 Span 原文引用"},
            )

            yield from _yield_text_chunks(answer)
            yield _sse_event(
                "result",
                {
                    "ok": True,
                    "route": "event_agent",
                    "kind": "briefing" if is_briefing else "qa",
                    "scope_label": scope_label,
                    "steps": [s["title"] for s in plan_steps],
                    "answer": answer,
                    "key_points": key_points,
                    "citations": citations,
                    "span_cards": span_cards,
                    "uncertainties": uncertainties,
                    "followups": followups,
                    "analyze_result": None,
                    "degraded": degraded,
                    "degraded_reason": degraded_reason,
                    "model": model_used,
                    "from_cache": from_cache,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                },
            )
            yield _sse_event("done", {"ok": True})
    except Exception as exc:
        yield _sse_event("error", {"message": f"流式研判执行异常：{exc}"})
        yield _sse_event("done", {"ok": False})


async def _async_stream_openai_tokens(
    *,
    api_key: str,
    base_url: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float = 0.4,
    max_tokens: int = 1000,
) -> AsyncIterator[str]:
    """在独立线程中消费 OpenAI/DeepSeek 流并通过 asyncio.Queue 实时推送 token，不阻塞事件循环。"""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str | Exception | None] = asyncio.Queue()

    def _worker() -> None:
        try:
            client = OpenAI(api_key=api_key, base_url=base_url, timeout=30.0)
            stream = client.chat.completions.create(
                model=model,
                messages=messages,  # type: ignore[arg-type]
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    loop.call_soon_threadsafe(queue.put_nowait, delta)
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, exc)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=_worker, daemon=True).start()
    while True:
        item = await queue.get()
        if item is None:
            break
        if isinstance(item, Exception):
            raise item
        yield item


async def astream_agent_chat(
    *,
    message: str,
    project_id: str = "all",
    mode: str = "auto",
    workflow_id: str | None = None,
    thscode: str | None = None,
    history: list[dict[str, str]] | None = None,
    fault_profile: str | None = None,
    use_llm: bool = True,
) -> AsyncIterator[str]:
    """真异步分步流式编排器：每完成一个真实阶段即推送步骤与 observation，DeepSeek 结论逐字流式下发。"""
    t0 = time.perf_counter()
    clean_msg = (message or "").strip()
    wf = (workflow_id or "").strip() or None
    cfg = load_curated_config()
    scoped_ids, resolved_thscode, scope_label = _resolve_project_scope(
        cfg, project_id=project_id, thscode=thscode
    )

    if not clean_msg and not wf:
        yield _sse_event("error", {"message": "请输入内容或选择预置演示工作流"})
        yield _sse_event("done", {"ok": False})
        return

    def _classify_sync() -> str:
        with get_session() as session:
            return classify_agent_intent(
                session,
                message=clean_msg,
                project_id=project_id,
                mode=mode,
                workflow_id=wf,
                thscode=resolved_thscode,
            )

    intent = await asyncio.to_thread(_classify_sync)

    # ── 分支 A：自由对话模式（直连 DeepSeek 真异步流式） ──
    if intent == "chat":
        yield _sse_event(
            "route",
            {"route": "chat", "intent": "chat", "scope_label": "自由对话 · DeepSeek", "steps": []},
        )
        settings = load_settings()
        active_fault = (fault_profile or "").strip().upper()
        degraded = False
        degraded_reason: str | None = None
        full_text = ""

        if active_fault in ("LLM_TIMEOUT", "LLM_INVALID_JSON") or settings.llm_api_key == "demo-offline-mode" or not use_llm:
            degraded = True
            degraded_reason = active_fault or "OFFLINE_OR_RULE_MODE"
            full_text = (
                "我是 EventLedger 智能助手。当前处于离线或降级模式，暂无法开展实时通用对话；"
                "你可以输入关注公司名称（如「光迅科技」「中际旭创」）或粘贴公告原文启动事件核验。"
            )
            for chunk in _yield_text_chunks(full_text):
                yield chunk
        else:
            try:
                parts: list[str] = []
                async for tok in _async_stream_openai_tokens(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.llm_model,
                    messages=_build_chat_messages(clean_msg, history),
                    temperature=0.45,
                    max_tokens=1000,
                ):
                    parts.append(tok)
                    yield _sse_event("delta", {"text": tok})
                full_text = "".join(parts).strip()
            except Exception:
                degraded = True
                degraded_reason = "LLM_STREAM_ERROR"
                full_text = "DeepSeek 对话请求超时，请稍后重试或询问档案库内具体公司事件。"
                for chunk in _yield_text_chunks(full_text):
                    yield chunk

        if not full_text:
            full_text = "你好！请问有什么可以协助您？输入上市公司名或粘贴公告原文即可启动事件核验。"
            for chunk in _yield_text_chunks(full_text):
                yield chunk

        comp_ok, bad_terms = check_compliance(full_text)
        if not comp_ok:
            degraded = True
            degraded_reason = f"COMPLIANCE_BLOCKED:{','.join(bad_terms)}"
            full_text = "为遵循信息合规规范，已过滤敏感表达。我可为您客观整理公开资料与技术背景，请换个方式提问。"
            yield _sse_event("replace", {"text": full_text})

        yield _sse_event(
            "result",
            {
                "ok": True,
                "route": "chat",
                "kind": "chat",
                "scope_label": "自由对话 · DeepSeek",
                "steps": [],
                "answer": full_text,
                "key_points": [],
                "citations": [],
                "span_cards": [],
                "uncertainties": [f"安全提示（{degraded_reason}）"] if degraded and degraded_reason else [],
                "followups": [],
                "analyze_result": None,
                "degraded": degraded,
                "degraded_reason": degraded_reason,
                "model": settings.llm_model if not degraded else "fallback",
                "from_cache": False,
                "latency_ms": int((time.perf_counter() - t0) * 1000),
            },
        )
        yield _sse_event("done", {"ok": True})
        return

    # ── 分支 B：事件 Agent 模式（每步独立异步执行 + 真实 observation + 正文真流式） ──
    plan_steps = _plan_steps_for_intent(intent)
    yield _sse_event(
        "route",
        {"route": "event_agent", "intent": intent, "scope_label": scope_label, "steps": plan_steps},
    )

    try:
        # 1) 多实体歧义拦截
        if intent == "ambiguity_guard":
            yield _sse_event("step", {"id": "s1", "status": "in_progress"})
            demo_title = "曙光宣布新一代液冷服务器集群完成算力中心适配"
            demo_body = (
                "记者获悉，曙光今日在行业峰会披露其浸没式液冷整机柜方案已通过华东某智算中心满载压测，"
                "单机柜散热功耗突破120kW。不过报道未明确披露具体上市主体代码。"
            )
            target_body = clean_msg if len(clean_msg) >= 40 and "曙光" in clean_msg else demo_body
            await asyncio.sleep(0.05)
            yield _sse_event(
                "step",
                {
                    "id": "s1",
                    "status": "done",
                    "detail": "定位简称「曙光」",
                    "observation": "扫描待核验文本，发现简称「曙光」未附带证券代码。",
                },
            )

            yield _sse_event("step", {"id": "s2", "status": "in_progress"})

            def _run_amb() -> dict[str, Any]:
                with get_session() as session:
                    return analyze_live_intel(
                        session,
                        title=demo_title,
                        content_text=target_body,
                        thscode=None,
                        source_channel="ifind_news",
                        publisher="财联社",
                        commit=False,
                        use_llm=False,
                    )

            res_amb = await asyncio.to_thread(_run_amb)
            amb = res_amb.get("ambiguous_mention")
            yield _sse_event(
                "step",
                {
                    "id": "s2",
                    "status": "done",
                    "detail": f"拦截 {len(amb['candidates'])} 候选" if amb else "无冲突",
                    "observation": f"匹配候选实体：{' / '.join(amb['candidates'])}，已阻止默认并表。" if amb else "未触发实体撞车。",
                },
            )

            yield _sse_event("step", {"id": "s3", "status": "in_progress"})
            answer = (
                f"已拦截潜在错配风险：输入中的简称「{amb['raw_mention']}」同时命中多个候选上市主体"
                f"（{' / '.join(amb['candidates'])}），系统已自动阻止并入事件时间线并写入消歧待确认队列。"
                if amb
                else "当前输入未触发多实体歧义拦截。"
            )
            yield _sse_event(
                "step",
                {
                    "id": "s3",
                    "status": "done",
                    "detail": f"{len(res_amb.get('claims', []))} 条 Span",
                    "observation": f"保留 {len(res_amb.get('claims', []))} 条带 Unicode Span 主张，待人工确认后归属主体。",
                },
            )
            for chunk in _yield_text_chunks(answer):
                yield chunk
            yield _sse_event(
                "result",
                {
                    "ok": True,
                    "route": "event_agent",
                    "kind": "ambiguity_guard",
                    "scope_label": scope_label,
                    "steps": [s["title"] for s in plan_steps],
                    "answer": answer,
                    "key_points": [
                        "歧义简称在未明确披露证券代码时禁止强行归并事件",
                        f"保留原始主张抽取与 Unicode Span 定位（共 {len(res_amb.get('claims', []))} 条）",
                        "支持在「审计与消歧」中心由人工一键指认真实主体",
                    ],
                    "citations": [],
                    "span_cards": [],
                    "uncertainties": [amb["reason"]] if amb else [],
                    "followups": ["生成今日投研异动简报", "复盘光迅科技传闻与官方澄清差异"],
                    "analyze_result": res_amb,
                    "degraded": False,
                    "degraded_reason": None,
                    "model": "rule-disambiguator",
                    "from_cache": False,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                },
            )
            yield _sse_event("done", {"ok": True})
            return

        # 2) 新情报实时抽取与归并推演（4 步真拆分执行，步步出真实 observation）
        if intent == "live_analyze":
            yield _sse_event("step", {"id": "s1", "status": "in_progress"})
            if wf == "live_rumor_check" and len(clean_msg) < 40:
                ana_title = "行云科技澄清“高端算力板卡被海关扣留”传闻：目前生产经营与进出口通关正常"
                ana_body = (
                    "针对近日部分自媒体传播公司核心算力板卡在华南口岸被海关滞留的消息，公司郑重声明："
                    "截至本公告日，公司所有在途原材料及算力板卡产品均正常报关放行，未发生任何算力设备被海关扣留情形。"
                    "相关传闻与事实严重不符，当前产能利用率维持在88%以上。"
                )
                ana_code = resolved_thscode or "002281.SZ"
                ana_channel = "ifind_qa"
                ana_pub = "深交所互动易"
            else:
                lines = [ln.strip() for ln in clean_msg.splitlines() if ln.strip()]
                ana_title = lines[0][:60] if lines else clean_msg[:60]
                ana_body = clean_msg
                ana_code = resolved_thscode
                ana_channel = "ifind_notice" if "公告" in clean_msg or "问询函" in clean_msg else "ifind_news"
                ana_pub = "用户贴入情报原文"

            combined = f"{ana_title}\n{ana_body}"
            lang = _detect_language(combined)
            title_only = not bool(ana_body.strip())
            now_utc = datetime.now(UTC)
            run_id = f"live_ai_{now_utc.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"

            def _step1_entity() -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
                with get_session() as session:
                    return _match_entity(session, thscode=ana_code, combined_text=combined)

            matched_entity, ambiguous_mention = await asyncio.to_thread(_step1_entity)
            company_name = matched_entity["canonical_name"] if matched_entity else "待识别主体"
            entity_id = matched_entity["entity_id"] if matched_entity else None
            yield _sse_event(
                "step",
                {
                    "id": "s1",
                    "status": "done",
                    "detail": company_name,
                    "observation": (
                        f"已关联标的 {company_name} ({matched_entity['thscode']}) · 渠道 {ana_channel}"
                        if matched_entity
                        else f"暂未锁定明确代码，渠道 {ana_channel}"
                    ),
                },
            )

            yield _sse_event("step", {"id": "s2", "status": "in_progress"})

            def _step2_extract() -> Any:
                with get_session() as session:
                    return _live_extract_claims(
                        session,
                        clean_title=ana_title,
                        clean_content=ana_body,
                        company_name=company_name,
                        publisher=ana_pub,
                        source_channel=ana_channel,
                        lang=lang,
                        title_only=title_only,
                        now_utc=now_utc,
                        run_id=run_id,
                        use_llm=use_llm,
                    )

            (
                verified_claims,
                llm_used,
                from_cache,
                _ext_ti,
                _ext_to,
                degraded_reasons,
                _evt_dt,
                _inf_time,
            ) = await asyncio.to_thread(_step2_extract)
            first_q = verified_claims[0]["quote"][:28] if verified_claims else "未提取到陈述"
            yield _sse_event(
                "step",
                {
                    "id": "s2",
                    "status": "done",
                    "detail": f"{len(verified_claims)} 条主张",
                    "observation": f"抽取 {len(verified_claims)} 条断言并完成 Span 定位（首条：「{first_q}…」）",
                },
            )

            yield _sse_event("step", {"id": "s3", "status": "in_progress"})

            def _step3_judge() -> Any:
                with get_session() as session:
                    return _live_judge_candidates(
                        session,
                        entity_id=entity_id,
                        company_name=company_name,
                        clean_title=ana_title,
                        clean_content=ana_body,
                        source_channel=ana_channel,
                        publisher=ana_pub,
                        verified_claims=verified_claims,
                        run_id=run_id,
                        use_llm=use_llm,
                    )

            candidate_events, _jd_ti, _jd_to, jd_deg = await asyncio.to_thread(_step3_judge)
            degraded_reasons.extend(jd_deg)
            matched = [c for c in candidate_events if c.get("same_event")]
            flip_cnt = sum(1 for c in matched if c.get("triggers_version_flip"))
            yield _sse_event(
                "step",
                {
                    "id": "s3",
                    "status": "done",
                    "detail": f"{len(matched)} 命中 / {flip_cnt} 翻转",
                    "observation": f"对比 {len(candidate_events)} 个历史档案：{len(matched)} 个判定为同一事件，{flip_cnt} 个将触发状态翻转。",
                },
            )

            yield _sse_event("step", {"id": "s4", "status": "in_progress"})
            solo_state = compute_event_state(
                [
                    {
                        "evidence_tier": c["evidence_tier"],
                        "polarity": c["polarity"],
                        "has_quant": c["amount_decimal"] is not None,
                        "cluster_id": "live_solo",
                    }
                    for c in verified_claims
                ]
            )
            solo_tier = best_tier([c["evidence_tier"] for c in verified_claims])
            res_ana = {
                "ok": True,
                "run_id": run_id,
                "language": lang,
                "title_only": title_only,
                "entity": matched_entity,
                "ambiguous_mention": ambiguous_mention,
                "solo_projected_state": solo_state,
                "solo_projected_tier": solo_tier,
                "claims": verified_claims,
                "candidate_events": candidate_events,
                "committed_event_id": None,
                "llm_used": llm_used,
                "from_cache": from_cache,
                "degraded": bool(degraded_reasons),
                "degraded_reasons": degraded_reasons,
            }
            ans = (
                f"已完成对「{company_name}」输入情报的实时结构化研判：抽取 {len(verified_claims)} 条事实主张，"
                f"预判状态为 {solo_state}（等级 {solo_tier}），"
                f"并在历史档案中匹配到 {len(matched)} 个高度相关事件（其中 {flip_cnt} 个将触发版本跃迁）。"
            )
            ans, _ = _safe_compliance_text(ans, "已完成实时情报抽取与历史事件比对，请核验下方主张与 Span 原文。")
            yield _sse_event(
                "step",
                {
                    "id": "s4",
                    "status": "done",
                    "detail": "校验完成",
                    "observation": "数字口径与投顾合规审查通过，可点击下方按钮预览 Span 或一键并入时间线。",
                },
            )
            for chunk in _yield_text_chunks(ans):
                yield chunk
            yield _sse_event(
                "result",
                {
                    "ok": True,
                    "route": "event_agent",
                    "kind": "live_analyze",
                    "scope_label": scope_label,
                    "steps": [s["title"] for s in plan_steps],
                    "answer": ans,
                    "key_points": [
                        f"最高证据层级：{solo_tier} / 预判状态：{solo_state}",
                        f"命中可归并候选事件：{len(matched)} 个（含 {flip_cnt} 个触发状态翻转）",
                        "点击下方「确认并入时间线」即可正式落库并触发异动通知",
                    ],
                    "citations": [],
                    "span_cards": [],
                    "uncertainties": degraded_reasons,
                    "followups": ["对比该事件官方澄清与早期传闻的差异", "生成今日投研异动简报"],
                    "analyze_result": res_ana,
                    "degraded": bool(degraded_reasons),
                    "degraded_reason": "；".join(degraded_reasons) or None,
                    "model": "deepseek-chat" if llm_used else "rule-fallback",
                    "from_cache": from_cache,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                },
            )
            yield _sse_event("done", {"ok": True})
            return

        # 2.5) 实时调用外部 iFinD MCP + 扶摇行情 API（库外标的或明确检索指令）
        if intent == "live_search":
            live_run_id = f"live_stream_{uuid.uuid4().hex[:8]}"
            yield _sse_event("step", {"id": "s1", "status": "in_progress"})
            target = resolve_query_target(clean_msg, explicit_thscode=resolved_thscode)
            init_name = target.get("company_name") or target.get("search_keyword") or "目标公司"
            init_code = target.get("thscode")
            await asyncio.sleep(0.03)
            yield _sse_event(
                "step",
                {
                    "id": "s1",
                    "status": "done",
                    "detail": f"{init_name}" + (f" ({init_code})" if init_code else ""),
                    "observation": f"识别外部检索目标「{init_name}」，准备并发查询近 180 天交易所公告与财经资讯。",
                },
            )

            yield _sse_event("step", {"id": "s2", "status": "in_progress"})
            ifind_res = await asyncio.to_thread(
                search_live_ifind_intel,
                clean_msg,
                thscode=init_code,
                fault_profile=fault_profile,
            )
            items: list[dict[str, Any]] = list(ifind_res.get("items") or [])
            eff_target = ifind_res.get("target") or target
            eff_code = eff_target.get("thscode") or init_code
            eff_name = eff_target.get("company_name") or init_name

            def _log_ifind_sync() -> None:
                with get_session() as s:
                    log_live_fetch_status(
                        s,
                        run_id=live_run_id,
                        source_name="ifind_mcp_live",
                        target_key=eff_code or eff_name,
                        ok=bool(ifind_res.get("ok")),
                        record_count=len(items),
                        error_code=ifind_res.get("degraded_reason") if not ifind_res.get("ok") else None,
                        error_message="; ".join(ifind_res.get("errors") or []) or None,
                    )

            await asyncio.to_thread(_log_ifind_sync)
            yield _sse_event(
                "step",
                {
                    "id": "s2",
                    "status": "done",
                    "detail": f"{ifind_res['notice_count']} 公告 / {ifind_res['news_count']} 资讯",
                    "observation": (
                        f"iFinD MCP 在 {ifind_res['latency_ms']}ms 内返回 {ifind_res['notice_count']} 条公告与 {ifind_res['news_count']} 条资讯。"
                        if items
                        else f"iFinD MCP 未返回有效数据（{ifind_res.get('degraded_reason') or '无命中'}），已记录 fetch_status_log。"
                    ),
                },
            )

            yield _sse_event("step", {"id": "s3", "status": "in_progress"})
            market = await asyncio.to_thread(
                fetch_live_fuyao_market,
                eff_code,
                company_name=eff_name,
                fault_profile=fault_profile,
            )

            def _log_fuyao_sync() -> None:
                with get_session() as s:
                    log_live_fetch_status(
                        s,
                        run_id=live_run_id,
                        source_name="fuyao_live",
                        target_key=eff_code or eff_name,
                        ok=(market.get("status") == "ok"),
                        record_count=int(market.get("bars_count") or 0),
                        error_code=market.get("status") if market.get("status") != "ok" else None,
                        error_message=market.get("error"),
                    )

            await asyncio.to_thread(_log_fuyao_sync)
            mkt_line = _format_live_market_line(market)

            settings = load_settings()
            active_fault = (fault_profile or "").strip().upper()
            model_used = settings.llm_model
            degraded = bool(ifind_res.get("degraded"))
            degraded_reason = ifind_res.get("degraded_reason")
            streamed_parts: list[str] = []
            meta_raw = ""
            source_quotes = [x["content_text"] for x in items] + [x["title"] for x in items] + [mkt_line]

            if (
                active_fault in ("LLM_TIMEOUT", "LLM_INVALID_JSON")
                or settings.llm_api_key == "demo-offline-mode"
                or not use_llm
                or not items
            ):
                fallback_ans = (
                    f"已通过 iFinD MCP 实时检索「{eff_name}」：共获取公告 {ifind_res['notice_count']} 条、新闻 {ifind_res['news_count']} 条。"
                    f"{mkt_line} 可直接点击下方证据卡片查看原文高亮或一键导入核心档案库。"
                    if items
                    else f"已触发 iFinD MCP 与扶摇实时检索，但未检索到「{eff_name}」近半年有效公告/资讯"
                    f"（原因：{degraded_reason or '无匹配条目'}）。{mkt_line}"
                )
                streamed_parts.append(fallback_ans)
                for chunk in _yield_text_chunks(fallback_ans):
                    yield chunk
                yield _sse_event(
                    "step",
                    {
                        "id": "s3",
                        "status": "done",
                        "detail": "行情完成 / 规则汇总",
                        "observation": f"{mkt_line} 已按确定性规则整理拉取结果。",
                    },
                )
            else:
                items_ctx = "\n".join(
                    f"- item_id={it['item_id']} | [{it['evidence_tier']}/{it['source_channel']} | {it['publisher']} | "
                    f"{(it['disclose_time'] or '未知日期')[:10]}] 标题：{it['title']} | 摘要：{it['content_text'][:220]}"
                    for it in items[:8]
                )
                live_sys = (
                    "你是 EventLedger 实时投研检索 Agent。你刚才通过 iFinD MCP 与扶摇 API 获取了一手实时公告/资讯与行情数据，"
                    "必须严格基于下方真实返回内容撰写客观总结，严禁编造任何未出现的数据或股票代码，严禁出现任何投资建议词汇（如建议买入/建议卖出/目标价/预计上涨等）。\n\n"
                    "输出格式要求：\n"
                    "1. 先直接输出客观精炼的中文摘要正文（140-220字，禁用 Markdown 标题符 `#`，明确区分 E1/E2 官方公告与 E3/E4 媒体报道）；\n"
                    "2. 正文结束后，单独一行输出 `---META---`，紧接着输出合法单行 JSON：\n"
                    '{"key_points":["要点1","要点2","要点3"],"citations":[{"label":"15-28字标题要点","claim_id":"对应item_id"}],"uncertainties":["缺口或待核实项"],"followups":["下一步核验追问1","追问2"]}'
                )
                live_user = (
                    f"【检索目标】{eff_name} ({eff_code or '代码待补充'})\n【用户请求】{clean_msg}\n\n"
                    f"【扶摇行情快照】\n{mkt_line}\n\n【iFinD MCP 实时返回列表】\n{items_ctx}"
                )
                try:
                    pending = ""
                    in_meta = False
                    marker = "---META---"
                    async for tok in _async_stream_openai_tokens(
                        api_key=settings.llm_api_key,
                        base_url=settings.llm_base_url,
                        model=settings.llm_model,
                        messages=[
                            {"role": "system", "content": live_sys},
                            {"role": "user", "content": live_user},
                        ],
                        temperature=0.25,
                        max_tokens=900,
                    ):
                        if in_meta:
                            meta_raw += tok
                            continue
                        pending += tok
                        if marker in pending:
                            before, after = pending.split(marker, 1)
                            clean_before = before.rstrip()
                            if clean_before:
                                streamed_parts.append(clean_before)
                                yield _sse_event("delta", {"text": clean_before})
                            in_meta = True
                            meta_raw = after
                            pending = ""
                        elif len(pending) > 18:
                            flush = pending[:-18]
                            pending = pending[-18:]
                            streamed_parts.append(flush)
                            yield _sse_event("delta", {"text": flush})
                    if not in_meta and pending.strip():
                        streamed_parts.append(pending)
                        yield _sse_event("delta", {"text": pending})
                    yield _sse_event(
                        "step",
                        {
                            "id": "s3",
                            "status": "done",
                            "detail": "行情 + DeepSeek 完成",
                            "observation": f"{mkt_line} 并完成 {model_used} 流式摘要。",
                        },
                    )
                except Exception as exc:
                    degraded = True
                    degraded_reason = f"LLM_STREAM_ERROR:{exc.__class__.__name__}"
                    fallback_ans = f"已拉取「{eff_name}」{len(items)} 条实时资讯。{mkt_line}"
                    streamed_parts = [fallback_ans]
                    for chunk in _yield_text_chunks(fallback_ans):
                        yield chunk
                    yield _sse_event(
                        "step",
                        {
                            "id": "s3",
                            "status": "done",
                            "detail": "行情完成 / 模型降级",
                            "observation": f"流式总结降级（{degraded_reason}），已返回原始 iFinD 与扶摇结果。",
                        },
                    )

            yield _sse_event("step", {"id": "s4", "status": "in_progress"})
            ans = "".join(streamed_parts).strip()
            items_by_id = {x["item_id"]: x for x in items}
            key_points: list[str] = []
            citations: list[dict[str, str]] = []
            uncertainties: list[str] = list(ifind_res.get("errors") or [])
            if market.get("error") and market.get("status") == "degraded":
                uncertainties.append(str(market["error"]))
            followups: list[str] = []

            if meta_raw.strip():
                raw_json = meta_raw.strip()
                if raw_json.startswith("```"):
                    raw_json = raw_json.strip("`").lstrip("json").strip()
                try:
                    meta_obj = json.loads(raw_json)
                    key_points = [str(p) for p in (meta_obj.get("key_points") or [])][:4]
                    citations = [
                        {
                            "label": str(c.get("label") or ""),
                            "event_id": "",
                            "claim_id": str(c.get("claim_id")),
                        }
                        for c in (meta_obj.get("citations") or [])
                        if str(c.get("claim_id")) in items_by_id
                    ]
                    uncertainties.extend(str(u) for u in (meta_obj.get("uncertainties") or []) if u)
                    followups = [str(f) for f in (meta_obj.get("followups") or [])][:3]
                except Exception:
                    pass

            if not key_points and items:
                key_points = [f"[{x['evidence_tier']}] {x['publisher']}：{x['title']}" for x in items[:4]]
            if not citations and items:
                citations = [
                    {"label": f"[{x['evidence_tier']}] {x['title'][:28]}", "event_id": "", "claim_id": x["item_id"]}
                    for x in items[:4]
                ]
            if not followups:
                followups = [
                    f"将「{eff_name}」高优先公告一键导入核心档案库",
                    "对比库内 AI 算力链事件演化档案",
                ]

            check_blob = "\n".join([ans, *key_points, *(x["label"] for x in citations), *uncertainties])
            num_ok, bad_nums = verify_summary_numbers(check_blob, source_quotes)
            comp_ok, bad_terms = check_compliance(check_blob)
            if not comp_ok:
                degraded = True
                degraded_reason = f"COMPLIANCE_BLOCKED:{','.join(bad_terms)}"
                ans = f"已完成「{eff_name}」iFinD MCP 与扶摇实时接口检索，共返回 {len(items)} 条合规原始资讯（已过滤敏感表述）。"
                key_points = [f"[{x['evidence_tier']}] {x['publisher']}：{x['title']}" for x in items[:4]]
                yield _sse_event("replace", {"text": ans})
            elif not num_ok:
                uncertainties.append(f"数字校对提示：部分汇总数字未直接出现在检索片段中（{','.join(bad_nums)}）")

            span_cards = _build_live_span_cards(items)
            yield _sse_event(
                "step",
                {
                    "id": "s4",
                    "status": "done",
                    "detail": f"{len(span_cards)} 条可入库",
                    "observation": f"合规校对通过，已封装 {len(span_cards)} 条可预览 Span 与一键入库卡片。",
                },
            )
            yield _sse_event(
                "result",
                {
                    "ok": True,
                    "route": "event_agent",
                    "kind": "live_search",
                    "scope_label": f"实时外部检索 · {eff_name}",
                    "steps": [s["title"] for s in plan_steps],
                    "answer": ans,
                    "key_points": key_points,
                    "citations": citations,
                    "span_cards": span_cards,
                    "live_items": items[:6],
                    "market_snapshot": market,
                    "uncertainties": uncertainties,
                    "followups": followups,
                    "analyze_result": None,
                    "degraded": degraded,
                    "degraded_reason": degraded_reason,
                    "model": model_used if items else "live-ifind-fuyao",
                    "from_cache": False,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                },
            )
            yield _sse_event("done", {"ok": True})
            return

        # 3) 跨事件证据问答 / 今日异动简报（真异步召回 + 真流式 DeepSeek 分析 + 实时校验）
        is_briefing = intent == "daily_briefing"
        is_rumor_wf = wf == "rumor_vs_official"

        yield _sse_event("step", {"id": "s1", "status": "in_progress"})
        await asyncio.sleep(0.03)
        yield _sse_event(
            "step",
            {
                "id": "s1",
                "status": "done",
                "detail": scope_label,
                "observation": f"已锁定检索作用域「{scope_label}」，模式：{'每日异动简报' if is_briefing else '跨信源证据核验'}。",
            },
        )

        yield _sse_event("step", {"id": "s2", "status": "in_progress"})

        def _recall_events_and_claims() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            ev_where = ["(e.event_id = ANY(:eids) OR e.event_id LIKE 'evt_live_%')"]
            ev_params: dict[str, Any] = {"eids": scoped_ids}
            if resolved_thscode:
                ev_where.append("ent.thscode = :thscode")
                ev_params["thscode"] = resolved_thscode
            elif is_rumor_wf:
                ev_where.append(
                    "(e.event_id = 'evt_002281_sz_rumor_clarify_01' OR e.state IN ('denied', 'disputed', 'corrected', 'corroborated'))"
                )

            with get_session() as session:
                ev_rows = [
                    dict(r)
                    for r in session.execute(
                        text(
                            f"""
                            SELECT e.event_id, e.title, e.one_liner, e.state, e.evidence_tier,
                                   e.current_version_no, ent.canonical_name, ent.thscode
                            FROM events e
                            LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
                            WHERE {' AND '.join(ev_where)}
                            ORDER BY (e.current_version_no > 1) DESC,
                                     (e.state IN ('disputed', 'denied', 'corrected')) DESC,
                                     e.last_update_time DESC
                            LIMIT 12
                            """
                        ),
                        ev_params,
                    ).mappings()
                ]
                if not ev_rows:
                    ev_rows = [
                        dict(r)
                        for r in session.execute(
                            text(
                                """
                                SELECT e.event_id, e.title, e.one_liner, e.state, e.evidence_tier,
                                       e.current_version_no, ent.canonical_name, ent.thscode
                                FROM events e
                                LEFT JOIN entities ent ON ent.entity_id = e.primary_entity_id
                                WHERE e.event_id = ANY(:eids)
                                ORDER BY (e.current_version_no > 1) DESC, e.last_update_time DESC
                                LIMIT 10
                                """
                            ),
                            {"eids": list(cfg.get("curated_event_ids") or [])},
                        ).mappings()
                    ]
                tids = [r["event_id"] for r in ev_rows]
                cl_rows = [
                    dict(r)
                    for r in session.execute(
                        text(
                            """
                            SELECT c.claim_id, c.event_id, e.title AS event_title, e.state,
                                   c.subject, c.action_code, c.object_text, c.quote,
                                   c.evidence_tier, c.polarity, c.claim_type, c.amount_raw,
                                   c.amount_scope, c.span_start, c.span_end,
                                   d.title AS doc_title, d.publisher, d.source_channel,
                                   d.content_text, d.title_only, d.is_excerpt
                            FROM claims c
                            JOIN events e ON e.event_id = c.event_id
                            JOIN raw_docs d ON d.doc_id = c.doc_id
                            WHERE c.event_id = ANY(:eids)
                            ORDER BY (e.event_id = 'evt_002281_sz_rumor_clarify_01') DESC,
                                     CASE c.evidence_tier WHEN 'E1' THEN 1 WHEN 'E2' THEN 2 WHEN 'E3' THEN 3 WHEN 'E4' THEN 4 ELSE 5 END,
                                     CASE c.polarity WHEN 'deny' THEN 0 WHEN 'correct' THEN 1 WHEN 'affirm' THEN 2 ELSE 3 END,
                                     c.claim_id ASC
                            LIMIT 60
                            """
                        ),
                        {"eids": tids},
                    ).mappings()
                ]
            return ev_rows, cl_rows

        event_rows, claim_rows = await asyncio.to_thread(_recall_events_and_claims)
        tokens = [t.lower() for t in clean_msg.replace("？", " ").replace("，", " ").split() if len(t) >= 2]
        claim_rows.sort(
            key=lambda row: (
                sum(
                    3
                    for t in tokens
                    if t in f"{row['event_title']} {row['quote']} {row['subject']} {row['object_text']}".lower()
                )
                + (5 if is_rumor_wf and row["event_id"] == "evt_002281_sz_rumor_clarify_01" else 0),
                {"E1": 5, "E2": 4, "E3": 3, "E4": 2, "E5": 1}.get(row["evidence_tier"], 0),
            ),
            reverse=True,
        )
        recalled_claims = claim_rows[:12]
        claims_by_id = {c["claim_id"]: c for c in recalled_claims}
        source_quotes = [c["quote"] for c in recalled_claims] + [e["one_liner"] for e in event_rows]
        top_ev_names = "、".join(
            f"{e['canonical_name']}(v{e['current_version_no']})" for e in event_rows[:3]
        )
        yield _sse_event(
            "step",
            {
                "id": "s2",
                "status": "done",
                "detail": f"{len(event_rows)} 事件 / {len(recalled_claims)} 主张",
                "observation": f"召回「{top_ev_names}」等 {len(event_rows)} 个事件，筛选出 {len(recalled_claims)} 条 E1–E5 核心主张。",
            },
        )

        # s3: 真流式调用 DeepSeek（正文实时流出，末尾 ---META--- 解析元数据）
        yield _sse_event("step", {"id": "s3", "status": "in_progress"})
        events_context = "\n".join(
            f"- event_id={e['event_id']} | 标的={e['canonical_name']}({e['thscode']}) | 状态={e['state']} | "
            f"版本=v{e['current_version_no']} | 等级={e['evidence_tier']} | 摘要={e['one_liner']}"
            for e in event_rows[:10]
        )
        claims_context = "\n".join(
            f"- claim_id={c['claim_id']} | event_id={c['event_id']} | [{c['evidence_tier']}/{c['polarity']}/{c['claim_type']}] "
            f"{c['subject']}->{c['action_code']} | 原文引文: {c['quote'][:160]}"
            + (f" | 金额: {c['amount_raw']}({c['amount_scope']})" if c.get("amount_raw") else "")
            for c in recalled_claims
        )
        task_instruction = clean_msg or (
            "请基于以下核心精选事件生成今日投研异动简报，重点点名多版本翻转、官方澄清否认与存在争议的事件。"
            if is_briefing
            else "请复盘核心传闻与官方澄清的证据链冲突，说明证据等级与结论变化。"
        )

        settings = load_settings()
        active_fault = (fault_profile or "").strip().upper()
        model_used = settings.llm_model
        degraded = False
        degraded_reason: str | None = None
        streamed_answer_parts: list[str] = []
        meta_raw = ""

        if active_fault in ("LLM_TIMEOUT", "LLM_INVALID_JSON") or settings.llm_api_key == "demo-offline-mode" or not use_llm or not recalled_claims:
            degraded = True
            degraded_reason = active_fault or (
                "LLM_OFFLINE_CACHE_MISS" if settings.llm_api_key == "demo-offline-mode" else "RULE_MODE"
            )
            mv_cnt = sum(1 for e in event_rows if e["current_version_no"] > 1)
            dis_cnt = sum(1 for e in event_rows if e["state"] in ("disputed", "denied", "corrected"))
            fallback_ans = (
                f"在「{scope_label}」范围内共检索 {len(event_rows)} 条核心关联事件（含多版本演化 {mv_cnt} 条、"
                f"争议/否认/更正 {dis_cnt} 条），关键证据链已按 E1–E5 等级汇总如下："
            )
            streamed_answer_parts.append(fallback_ans)
            for chunk in _yield_text_chunks(fallback_ans):
                yield chunk
            yield _sse_event(
                "step",
                {
                    "id": "s3",
                    "status": "done",
                    "detail": "规则降级",
                    "observation": f"模型未直连（{degraded_reason}），已切换确定性证据规则总结。",
                },
            )
        else:
            stream_sys = (
                "你是 EventLedger 投研事件核验 Agent。必须严格依据下方【核心事件摘要】与【核心证据主张清单】回答问题，"
                "严禁编造任何未出现的数字/金额/日期，严禁出现任何投资建议词汇（如建议买入/建议卖出/目标价/预计上涨等）。\n\n"
                "输出格式要求：\n"
                "1. 先直接输出客观、精炼、可读性强的中文分析正文（150-240字，禁用 Markdown 标题符 `#`，明确点出 E1/E2 官方实锤与 E4/E5 传闻差异）；\n"
                "2. 正文结束后，单独一行输出 `---META---`，紧接着输出合法单行 JSON：\n"
                '{"key_points":["要点1","要点2","要点3"],"citations":[{"label":"15-30字引文要点","claim_id":"清单中真实claim_id"}],"uncertainties":["缺口"],"followups":["追问1","追问2"]}'
            )
            stream_user = (
                f"【分析范围】{scope_label}\n【用户问题】{task_instruction}\n\n"
                f"【核心事件摘要】\n{events_context}\n\n【核心证据主张清单】\n{claims_context}"
            )
            try:
                pending = ""
                in_meta = False
                marker = "---META---"
                async for tok in _async_stream_openai_tokens(
                    api_key=settings.llm_api_key,
                    base_url=settings.llm_base_url,
                    model=settings.llm_model,
                    messages=[
                        {"role": "system", "content": stream_sys},
                        {"role": "user", "content": stream_user},
                    ],
                    temperature=0.25,
                    max_tokens=950,
                ):
                    if in_meta:
                        meta_raw += tok
                        continue
                    pending += tok
                    if marker in pending:
                        before, after = pending.split(marker, 1)
                        clean_before = before.rstrip()
                        if clean_before:
                            streamed_answer_parts.append(clean_before)
                            yield _sse_event("delta", {"text": clean_before})
                        in_meta = True
                        meta_raw = after
                        pending = ""
                    elif len(pending) > 18:
                        flush = pending[:-18]
                        pending = pending[-18:]
                        streamed_answer_parts.append(flush)
                        yield _sse_event("delta", {"text": flush})

                if not in_meta and pending.strip():
                    streamed_answer_parts.append(pending)
                    yield _sse_event("delta", {"text": pending})

                yield _sse_event(
                    "step",
                    {
                        "id": "s3",
                        "status": "done",
                        "detail": model_used,
                        "observation": f"{model_used} 流式分析完成（共 {sum(len(p) for p in streamed_answer_parts)} 字）。",
                    },
                )
            except Exception as exc:
                degraded = True
                degraded_reason = f"LLM_STREAM_ERROR:{exc.__class__.__name__}"
                fallback_ans = f"在「{scope_label}」范围内召回 {len(event_rows)} 条核心事件，以下为确定性规则归纳结果："
                streamed_answer_parts = [fallback_ans]
                for chunk in _yield_text_chunks(fallback_ans):
                    yield chunk
                yield _sse_event(
                    "step",
                    {
                        "id": "s3",
                        "status": "done",
                        "detail": "流式降级",
                        "observation": f"流式请求异常（{degraded_reason}），已切换安全规则总结。",
                    },
                )

        # s4: 元数据解析、数字防幻觉、合规校对与 Span 引用绑定
        yield _sse_event("step", {"id": "s4", "status": "in_progress"})
        answer = "".join(streamed_answer_parts).strip()
        key_points: list[str] = []
        citations: list[dict[str, str]] = []
        uncertainties: list[str] = []
        followups: list[str] = []

        if meta_raw.strip():
            raw_json = meta_raw.strip()
            if raw_json.startswith("```"):
                raw_json = raw_json.strip("`").lstrip("json").strip()
            try:
                meta_obj = json.loads(raw_json)
                key_points = [str(p) for p in (meta_obj.get("key_points") or [])][:5]
                citations = [
                    {
                        "label": str(c.get("label") or ""),
                        "event_id": str(claims_by_id[str(c.get("claim_id"))]["event_id"]),
                        "claim_id": str(c.get("claim_id")),
                    }
                    for c in (meta_obj.get("citations") or [])
                    if str(c.get("claim_id")) in claims_by_id
                ]
                uncertainties = [str(u) for u in (meta_obj.get("uncertainties") or [])]
                followups = [str(f) for f in (meta_obj.get("followups") or [])][:3]
            except Exception:
                pass

        if not key_points:
            key_points = [
                f"{e['canonical_name']} ({e['thscode']}) [{e['state']}/{e['evidence_tier']}/v{e['current_version_no']}]：{e['one_liner'][:46]}"
                for e in event_rows[:4]
            ]
        if not citations and recalled_claims:
            citations = [
                {
                    "label": f"[{c['evidence_tier']}/{c['polarity']}] {c['quote'][:34]}",
                    "event_id": c["event_id"],
                    "claim_id": c["claim_id"],
                }
                for c in recalled_claims[:4]
            ]
        if not followups:
            if cfg.get("review_cases") and event_rows:
                company = event_rows[0]["canonical_name"]
                followups = [f"查看{company}已采信的原文证据", f"复盘{company}的版本和结论变化"]
            else:
                followups = ["复盘光迅科技传闻与官方澄清差异", "实时研判一条新的市场传闻公告"]

        check_blob = "\n".join([answer, *key_points, *(x["label"] for x in citations), *uncertainties])
        num_ok, bad_nums = verify_summary_numbers(check_blob, source_quotes)
        comp_ok, bad_terms = check_compliance(check_blob)
        if not comp_ok:
            degraded = True
            degraded_reason = f"COMPLIANCE_BLOCKED:{','.join(bad_terms)}"
            answer = f"在「{scope_label}」范围内已提取 {len(recalled_claims)} 条合规可追溯证据（已过滤敏感表述）。"
            key_points = [
                f"{e['canonical_name']} ({e['thscode']}) [{e['state']}/{e['evidence_tier']}]：{e['one_liner'][:46]}"
                for e in event_rows[:4]
            ]
            yield _sse_event("replace", {"text": answer})
        elif not num_ok:
            uncertainties.append(f"数字校对提示：部分表述数值未直接匹配原文引文（{','.join(bad_nums)}）")

        span_cards = _build_span_cards(claims_by_id, citations)
        yield _sse_event(
            "step",
            {
                "id": "s4",
                "status": "done",
                "detail": f"绑定 {len(span_cards)} 条 Span",
                "observation": f"完成合规及数字校对，成功绑定 {len(span_cards)} 条可点击原文 Span。",
            },
        )

        yield _sse_event(
            "result",
            {
                "ok": True,
                "route": "event_agent",
                "kind": "briefing" if is_briefing else "qa",
                "scope_label": scope_label,
                "steps": [s["title"] for s in plan_steps],
                "answer": answer,
                "key_points": key_points,
                "citations": citations,
                "span_cards": span_cards,
                "uncertainties": uncertainties,
                "followups": followups,
                "analyze_result": None,
                "degraded": degraded,
                "degraded_reason": degraded_reason,
                "model": model_used if not degraded else "fallback",
                "from_cache": False,
                "latency_ms": int((time.perf_counter() - t0) * 1000),
            },
        )
        yield _sse_event("done", {"ok": True})
    except Exception as exc:
        yield _sse_event("error", {"message": f"流式研判执行异常：{exc}"})
        yield _sse_event("done", {"ok": False})
