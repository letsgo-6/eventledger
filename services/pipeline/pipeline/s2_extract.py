"""S2 断言抽取阶段：规则 + DeepSeek 结构化抽取、Span 强校验、批量入库与边界标记。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import load_settings
from llm.client import extract_claims_with_llm, load_prompt
from rules.amount_norm import parse_amount
from rules.clustering import classify_action_code
from rules.span import locate_quote_span
from rules.tier_and_guard import (
    classify_polarity,
    compute_evidence_tier,
    guard_claim_type,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLD_SEED_PATH = REPO_ROOT / "data" / "gold" / "gold_seed.json"
MANIFEST_PATH = REPO_ROOT / "data" / "fixtures" / "manifest.json"


def _load_llm_target_doc_ids() -> set[str]:
    """选取核心演示链 + 12 槽位代表文档走 DeepSeek 结构化抽取（控制预算与耗时）。"""
    targets: set[str] = set()
    if GOLD_SEED_PATH.is_file():
        seed = json.loads(GOLD_SEED_PATH.read_text(encoding="utf-8"))
        for ch in seed.get("chains", []):
            targets.update(ch.get("doc_ids", []))
    if MANIFEST_PATH.is_file():
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        for slot in manifest.get("slots_coverage", []):
            targets.update(slot.get("doc_ids", [])[:4])
    return targets


def _rule_extract_candidates(
    *,
    title: str,
    content_text: str,
    company_name: str,
    title_only: bool,
) -> list[dict[str, Any]]:
    """确定性规则断言抽取器（用于非核心全量文档或 LLM 降级兜底）。"""
    source_text = title if (title_only or not content_text.strip()) else content_text
    if not source_text.strip():
        return []

    if title_only or not content_text.strip():
        sentences = [title.strip()]
    else:
        raw_sents = [s.strip() for s in re.split(r"[。\n；;]+", source_text) if len(s.strip()) >= 10]
        scored: list[tuple[int, str]] = []
        for s in raw_sents[:15]:
            if any(noise in s for noise in ("本公司及董事会", "虚假记载", "误导性陈述", "以上仅为正文", "省略")):
                continue
            score = 0
            if any(k in s for k in ("澄清", "不属实", "否认", "更正", "框架", "订单", "亿元", "万元", "营业收入", "净利润")):
                score += 3
            if re.search(r"\d", s):
                score += 1
            scored.append((score, s))
        scored.sort(key=lambda x: x[0], reverse=True)
        sentences = [s for _, s in scored[:2]] or (raw_sents[:1] if raw_sents else [source_text[:80].strip()])

    results: list[dict[str, Any]] = []
    for sent in sentences:
        amt = parse_amount(sent)
        pol = classify_polarity(f"{title}\n{sent}")
        act = classify_action_code(title, sent)
        results.append(
            {
                "subject": company_name or "目标公司",
                "action_code": act,
                "object_text": sent[:120],
                "quote": sent,
                "claim_type": "fact" if pol in ("affirm", "deny", "correct") else "inference",
                "polarity": pol,
                "amount_scope": amt.amount_scope if amt else "unknown",
                "confidence": 0.72,
            }
        )
    return results


def _build_cache_key_and_payload(doc: dict[str, Any], prompt_id: str, prompt_version: str, model: str) -> tuple[str, str, str]:
    disclose_date = doc["disclose_time"].strftime("%Y-%m-%d") if doc["disclose_time"] else "未知"
    clipped_text = (doc["content_text"] or "")[:2800]
    user_payload = (
        f"标的：{doc['company_name'] or '未知标的'}\n"
        f"发布方：{doc['publisher']}\n"
        f"披露日期：{disclose_date}\n"
        f"标题：{doc['title']}\n"
        f"正文：\n{clipped_text}"
    )
    input_hash = hashlib.sha256(user_payload.encode("utf-8")).hexdigest()
    cache_key = f"{prompt_id}:{prompt_version}:{model}:{input_hash}"
    return cache_key, input_hash, user_payload


def _call_llm_no_db(doc: dict[str, Any], fault_profile: str | None) -> tuple[str, Any]:
    disclose_date = doc["disclose_time"].strftime("%Y-%m-%d") if doc["disclose_time"] else "未知"
    res = extract_claims_with_llm(
        doc_id=doc["doc_id"],
        title=doc["title"],
        content_text=doc["content_text"] or "",
        company_name=doc["company_name"] or "未知标的",
        publisher=doc["publisher"],
        disclose_date=disclose_date,
        session=None,
        run_id=None,
        fault_profile=fault_profile,
    )
    return doc["doc_id"], res


def run_s2_extract(
    session: Session,
    *,
    run_id: str,
    fault_profile: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """执行 S2 断言抽取、Span 校验与规则护栏批量入库。"""
    settings = load_settings()
    prompt_cfg = load_prompt("claim_extract_v1.json")
    prompt_id = prompt_cfg["id"]
    prompt_version = prompt_cfg["version"]
    model = settings.llm_model

    docs = session.execute(
        text(
            """
            SELECT d.doc_id, d.primary_entity_id, e.canonical_name AS company_name,
                   d.source_channel, d.publisher, d.title, d.content_text,
                   d.language, d.title_only, d.disclose_time, d.event_time,
                   d.is_inferred_time, d.raw_meta
            FROM raw_docs d
            LEFT JOIN entities e ON e.entity_id = d.primary_entity_id
            WHERE NOT (
                d.source_channel IN ('demo_media', 'demo_notice')
                AND EXISTS (
                    SELECT 1 FROM entity_mentions m
                    WHERE m.doc_id = d.doc_id AND m.status = 'unresolved'
                )
            )
            ORDER BY d.doc_id ASC
            """
        )
    ).mappings().all()

    existing_doc_claims = {
        r["doc_id"]
        for r in session.execute(text("SELECT DISTINCT doc_id FROM claims")).mappings()
    }
    existing_cache = {
        r["cache_key"]: r["output_json"]
        for r in session.execute(text("SELECT cache_key, output_json FROM llm_cache")).mappings()
    }

    llm_target_ids = _load_llm_target_doc_ids()
    llm_to_call: list[dict[str, Any]] = []
    llm_cached_results: dict[str, list[dict[str, Any]]] = {}
    en_updates: list[dict[str, Any]] = []
    cache_inserts: list[dict[str, Any]] = []
    audit_inserts: list[dict[str, Any]] = []

    skipped_en = 0
    title_only_processed = 0
    degraded_docs = 0
    span_rejected = 0

    for d in docs:
        if d["language"] == "en":
            skipped_en += 1
            raw_meta_val = d["raw_meta"]
            if isinstance(raw_meta_val, str):
                try:
                    raw_meta_val = json.loads(raw_meta_val)
                except json.JSONDecodeError:
                    raw_meta_val = {}
            meta = dict(raw_meta_val) if isinstance(raw_meta_val, dict) else {}
            meta["unprocessed_reason"] = "english_unprocessed"
            en_updates.append({"did": d["doc_id"], "meta": meta})
            continue
        if d["doc_id"] in existing_doc_claims:
            continue
        if use_llm and d["doc_id"] in llm_target_ids and not d["title_only"] and (d["content_text"] or "").strip():
            dd = dict(d)
            ckey, ihash, payload_text = _build_cache_key_and_payload(dd, prompt_id, prompt_version, model)
            if not fault_profile and ckey in existing_cache:
                out_obj = existing_cache[ckey]
                claims = out_obj.get("claims", []) if isinstance(out_obj, dict) else []
                llm_cached_results[dd["doc_id"]] = claims
                audit_inserts.append(
                    {
                        "run_id": run_id,
                        "actor": "llm_cache",
                        "action": "claim_extract",
                        "target_type": "raw_doc",
                        "target_id": dd["doc_id"],
                        "prompt_id": prompt_id,
                        "prompt_version": prompt_version,
                        "model": model,
                        "input_digest": ihash,
                        "input_excerpt": payload_text[:300],
                        "output_json": json.dumps(out_obj, ensure_ascii=False),
                        "confidence": claims[0].get("confidence") if claims else None,
                        "latency_ms": 1,
                        "tokens_in": 0,
                        "tokens_out": 0,
                    }
                )
            else:
                dd["_ckey"] = ckey
                dd["_ihash"] = ihash
                dd["_payload"] = payload_text
                llm_to_call.append(dd)

    if en_updates:
        session.execute(
            text(
                """
                UPDATE raw_docs AS d
                SET raw_meta = v.meta
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(did TEXT, meta JSONB)
                WHERE d.doc_id = v.did
                """
            ),
            {"rows_json": json.dumps(en_updates, ensure_ascii=False)},
        )

    # 1. 并发调用 DeepSeek（纯网络调用，不竞争 DB 连接）
    llm_live_results: dict[str, Any] = {}
    if llm_to_call:
        doc_by_id = {x["doc_id"]: x for x in llm_to_call}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(_call_llm_no_db, doc, fault_profile): doc["doc_id"] for doc in llm_to_call}
            for fut in as_completed(futures):
                did, res = fut.result()
                llm_live_results[did] = res
                dd = doc_by_id[did]
                if res.degraded:
                    degraded_docs += 1
                    audit_inserts.append(
                        {
                            "run_id": run_id,
                            "actor": "llm",
                            "action": "claim_extract_failed",
                            "target_type": "raw_doc",
                            "target_id": did,
                            "prompt_id": prompt_id,
                            "prompt_version": prompt_version,
                            "model": model,
                            "input_digest": dd["_ihash"],
                            "input_excerpt": dd["_payload"][:300],
                            "output_json": json.dumps({"error_code": res.error_code}, ensure_ascii=False),
                            "confidence": None,
                            "latency_ms": res.latency_ms,
                            "tokens_in": res.tokens_in,
                            "tokens_out": res.tokens_out,
                        }
                    )
                else:
                    out_obj = {"claims": res.claims}
                    out_str = json.dumps(out_obj, ensure_ascii=False)
                    cache_inserts.append(
                        {
                            "k": dd["_ckey"],
                            "task": prompt_id,
                            "pv": prompt_version,
                            "m": model,
                            "ih": dd["_ihash"],
                            "oj": out_str,
                            "ti": res.tokens_in,
                            "to": res.tokens_out,
                        }
                    )
                    audit_inserts.append(
                        {
                            "run_id": run_id,
                            "actor": "llm",
                            "action": "claim_extract",
                            "target_type": "raw_doc",
                            "target_id": did,
                            "prompt_id": prompt_id,
                            "prompt_version": prompt_version,
                            "model": model,
                            "input_digest": dd["_ihash"],
                            "input_excerpt": dd["_payload"][:300],
                            "output_json": out_str,
                            "confidence": res.claims[0].get("confidence") if res.claims else None,
                            "latency_ms": res.latency_ms,
                            "tokens_in": res.tokens_in,
                            "tokens_out": res.tokens_out,
                        }
                    )

    # 2. 组装全量待入库 claims（Span 严格校验 + 规则护栏）
    claim_inserts: list[dict[str, Any]] = []
    for d in docs:
        doc_id = d["doc_id"]
        if d["language"] == "en" or doc_id in existing_doc_claims:
            continue

        title_only = bool(d["title_only"])
        if title_only:
            title_only_processed += 1

        effective_text = d["title"] if (title_only or not (d["content_text"] or "").strip()) else d["content_text"]
        live_res = llm_live_results.get(doc_id)

        if doc_id in llm_cached_results and llm_cached_results[doc_id]:
            raw_candidates = llm_cached_results[doc_id]
            extractor_ver = "deepseek_v1"
        elif live_res is not None and not live_res.degraded and live_res.claims:
            raw_candidates = live_res.claims
            extractor_ver = "deepseek_v1"
        else:
            raw_candidates = _rule_extract_candidates(
                title=d["title"],
                content_text=d["content_text"] or "",
                company_name=d["company_name"] or "目标公司",
                title_only=title_only,
            )
            extractor_ver = "rule_fallback_v1" if (live_res is not None and live_res.degraded) else "rule_v1"

        doc_inserted = 0
        for idx, cand in enumerate(raw_candidates):
            quote_raw = (cand.get("quote") or "").strip()
            located = locate_quote_span(effective_text, quote_raw)
            if located is None:
                span_rejected += 1
                audit_inserts.append(
                    {
                        "run_id": run_id,
                        "actor": "span_guard",
                        "action": "span_rejected",
                        "target_type": "raw_doc",
                        "target_id": doc_id,
                        "prompt_id": None,
                        "prompt_version": None,
                        "model": None,
                        "input_digest": None,
                        "input_excerpt": None,
                        "output_json": json.dumps({"code": "SPAN_INVALID", "rejected_quote": quote_raw[:120]}, ensure_ascii=False),
                        "confidence": None,
                        "latency_ms": None,
                        "tokens_in": None,
                        "tokens_out": None,
                    }
                )
                continue

            span_start, span_end, exact_quote = located
            amt = parse_amount(exact_quote)
            has_quant = (amt is not None and amt.amount_decimal is not None) or bool(re.search(r"\d+(?:\.\d+)?\s*(?:%|亿元|万元|元|倍|台)", exact_quote))

            tier = compute_evidence_tier(
                source_channel=d["source_channel"],
                publisher=d["publisher"],
                title=d["title"],
                content_text=d["content_text"] or "",
                title_only=title_only,
                language=d["language"],
                has_quant=has_quant,
            )
            if tier is None:
                continue

            rule_pol = classify_polarity(f"{d['title']}\n{exact_quote}")
            cand_pol = cand.get("polarity", "neutral")
            polarity = rule_pol if rule_pol in ("deny", "correct") else (
                cand_pol if cand_pol in ("affirm", "deny", "correct", "neutral") else "neutral"
            )
            claim_type = guard_claim_type(
                cand.get("claim_type", "inference"),
                tier,
                exact_quote,
                has_quant,
            )
            scope = amt.amount_scope if amt else cand.get("amount_scope", "unknown")
            if scope not in ("new", "cumulative", "framework", "intent", "unknown"):
                scope = "unknown"

            subject = (cand.get("subject") or d["company_name"] or "目标公司").strip()
            action_code = cand.get("action_code") or classify_action_code(d["title"], exact_quote)
            object_text = (cand.get("object_text") or exact_quote[:120]).strip()
            fp = hashlib.sha1(f"{subject}|{action_code}|{polarity}|{scope}|{exact_quote[:30]}".encode("utf-8")).hexdigest()[:20]

            claim_inserts.append(
                {
                    "cid": f"clm_{doc_id}_{idx + 1:02d}",
                    "did": doc_id,
                    "subj": subject,
                    "act": action_code,
                    "obj": object_text,
                    "quote": exact_quote,
                    "ss": span_start,
                    "se": span_end,
                    "ct": claim_type,
                    "pol": polarity,
                    "tier": tier,
                    "conf": float(cand.get("confidence", 0.75)),
                    "adec": amt.amount_decimal if amt else None,
                    "araw": amt.amount_raw if amt else None,
                    "aunit": amt.amount_unit if amt else None,
                    "ascope": scope,
                    "ctime": d["event_time"] or d["disclose_time"],
                    "inf": bool(d["is_inferred_time"]) if d["event_time"] else False,
                    "fp": fp,
                    "ever": extractor_ver,
                }
            )
            doc_inserted += 1

        if doc_inserted == 0 and extractor_ver == "deepseek_v1":
            for idx, cand in enumerate(
                _rule_extract_candidates(
                    title=d["title"],
                    content_text=d["content_text"] or "",
                    company_name=d["company_name"] or "目标公司",
                    title_only=title_only,
                )
            ):
                located = locate_quote_span(effective_text, cand["quote"])
                if located is None:
                    continue
                span_start, span_end, exact_quote = located
                amt = parse_amount(exact_quote)
                has_quant = (amt is not None and amt.amount_decimal is not None) or bool(re.search(r"\d+(?:\.\d+)?\s*(?:%|亿元|万元|元)", exact_quote))
                tier = compute_evidence_tier(
                    source_channel=d["source_channel"],
                    publisher=d["publisher"],
                    title=d["title"],
                    content_text=d["content_text"] or "",
                    title_only=title_only,
                    language=d["language"],
                    has_quant=has_quant,
                )
                if tier is None:
                    continue
                pol = classify_polarity(f"{d['title']}\n{exact_quote}")
                ct = guard_claim_type(cand["claim_type"], tier, exact_quote, has_quant)
                claim_inserts.append(
                    {
                        "cid": f"clm_{doc_id}_fb{idx + 1:02d}",
                        "did": doc_id,
                        "subj": d["company_name"] or "目标公司",
                        "act": cand["action_code"],
                        "obj": exact_quote[:120],
                        "quote": exact_quote,
                        "ss": span_start,
                        "se": span_end,
                        "ct": ct,
                        "pol": pol,
                        "tier": tier,
                        "conf": 0.65,
                        "adec": amt.amount_decimal if amt else None,
                        "araw": amt.amount_raw if amt else None,
                        "aunit": amt.amount_unit if amt else None,
                        "ascope": amt.amount_scope if amt else "unknown",
                        "ctime": d["event_time"] or d["disclose_time"],
                        "inf": bool(d["is_inferred_time"]) if d["event_time"] else False,
                        "fp": hashlib.sha1(exact_quote[:40].encode("utf-8")).hexdigest()[:20],
                        "ever": "rule_span_fallback_v1",
                    }
                )

    # 3. 一次性批量落库
    if cache_inserts:
        session.execute(
            text(
                """
                INSERT INTO llm_cache (cache_key, task, prompt_version, model, input_hash, output_json, tokens_in, tokens_out)
                VALUES (:k, :task, :pv, :m, :ih, CAST(:oj AS jsonb), :ti, :to)
                ON CONFLICT (cache_key) DO NOTHING
                """
            ),
            cache_inserts,
        )

    if audit_inserts:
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
            audit_inserts,
        )

    if claim_inserts:
        session.execute(
            text(
                """
                INSERT INTO claims (
                    claim_id, doc_id, subject, action_code, object_text, quote,
                    span_start, span_end, claim_type, polarity, evidence_tier,
                    confidence, amount_decimal, amount_raw, amount_unit, amount_scope,
                    claim_time, is_inferred_time, fingerprint, extractor_version
                ) VALUES (
                    :cid, :did, :subj, :act, :obj, :quote,
                    :ss, :se, :ct, :pol, :tier,
                    :conf, :adec, :araw, :aunit, :ascope,
                    :ctime, :inf, :fp, :ever
                )
                ON CONFLICT (claim_id) DO NOTHING
                """
            ),
            claim_inserts,
        )

    return {
        "status": "degraded" if degraded_docs > 0 else "ok",
        "llm_docs_attempted": len(llm_to_call) + len(llm_cached_results),
        "llm_cache_hits": len(llm_cached_results),
        "llm_degraded_docs": degraded_docs,
        "claims_inserted": len(claim_inserts),
        "span_rejected": span_rejected,
        "english_skipped": skipped_en,
        "title_only_processed": title_only_processed,
    }
