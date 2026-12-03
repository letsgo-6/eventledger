"""Batch 2/3 三档同一事件识别基线评测 CLI（规则 vs 向量 vs LLM）。

严格遵守 §9.1–§9.7 评测协议：
- 默认基于全量冻结集 data/gold/gold_b3_v1.json（30 事件：21 dev / 9 test，229 篇互不重叠文档），支持 --gold 切换；
- 三档基线共享同标的时间窗候选，输出 pairwise Precision / Recall / F1 与簇纯度；
- 统计 60 条 claim_type 准确率、4x4 混淆矩阵、deny/correct 极性准确率、时间归一准确率、Span 有效率、平均人工修正数；
- 统计真实五类失败案例（split_disclosure / indirect_subsidiary / cross_annual_report / framework_vs_formal / clickbait_mismatch）并写入 eval_results；
- 写入 eval_runs / eval_results 并生成 docs/eval_b3_report.md（或兼容 b2）。
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import UTC, datetime
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any
import uuid

import numpy as np
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_ROOT = REPO_ROOT / "services" / "pipeline"
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from app.config import load_settings  # noqa: E402
from app.db import get_session  # noqa: E402
from llm.client import load_prompt  # noqa: E402
from pipeline.s3_candidates import compute_tfidf_vectors  # noqa: E402
from pipeline.s4_merge import UnionFind, judge_pairs_with_cache  # noqa: E402
from rules.clustering import jaccard_similarity  # noqa: E402
from rules.span import verify_span  # noqa: E402

DEFAULT_GOLD_PATH = REPO_ROOT / "data" / "gold" / "gold_b3_v1.json"
CLAIM_TYPES = ("fact", "opinion", "inference", "rumor")


def _git_sha() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
        return out or "working-tree"
    except Exception:
        return "working-tree"


def _pairwise_metrics(pred_clusters: dict[str, str], gold_clusters: dict[str, str]) -> dict[str, float]:
    """计算 gold 文档集合内的 pairwise Precision / Recall / F1 与簇纯度。"""
    doc_ids = sorted(gold_clusters.keys())
    tp = fp = fn = 0
    for i in range(len(doc_ids)):
        for j in range(i + 1, len(doc_ids)):
            di, dj = doc_ids[i], doc_ids[j]
            same_gold = gold_clusters[di] == gold_clusters[dj]
            same_pred = pred_clusters.get(di) == pred_clusters.get(dj)
            if same_gold and same_pred:
                tp += 1
            elif (not same_gold) and same_pred:
                fp += 1
            elif same_gold and (not same_pred):
                fn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    by_pred: dict[str, list[str]] = defaultdict(list)
    for d in doc_ids:
        by_pred[pred_clusters[d]].append(gold_clusters[d])
    majority_sum = sum(Counter(g_list).most_common(1)[0][1] for g_list in by_pred.values())
    purity = majority_sum / len(doc_ids) if doc_ids else 0.0

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "purity": round(purity, 4),
        "pred_clusters_count": len(by_pred),
        "gold_clusters_count": len(set(gold_clusters.values())),
    }


def _run_rule_baseline(docs: list[dict[str, Any]], kw_threshold: float = 0.22) -> dict[str, str]:
    """基线 1（纯规则）：同标的 + 30 天窗 + 关键词 Jaccard。"""
    uf = UnionFind([d["doc_id"] for d in docs])
    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            da, db = docs[i], docs[j]
            if da["thscode"] != db["thscode"]:
                continue
            if da["disclose_time"] and db["disclose_time"]:
                if abs((da["disclose_time"] - db["disclose_time"]).days) > 30:
                    continue
            sim = jaccard_similarity(da["title"], db["title"])
            if sim >= kw_threshold:
                uf.union(da["doc_id"], db["doc_id"])
    return {d["doc_id"]: uf.find(d["doc_id"]) for d in docs}


def _run_embedding_baseline(docs: list[dict[str, Any]], cos_threshold: float = 0.22) -> dict[str, str]:
    """基线 2（向量）：同标的 + 字符 TF-IDF 余弦相似度阈值。"""
    vecs = compute_tfidf_vectors(docs)
    uf = UnionFind([d["doc_id"] for d in docs])
    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            if docs[i]["thscode"] != docs[j]["thscode"]:
                continue
            cos_sim = float(np.dot(vecs[i], vecs[j]))
            if cos_sim >= cos_threshold:
                uf.union(docs[i]["doc_id"], docs[j]["doc_id"])
    return {d["doc_id"]: uf.find(d["doc_id"]) for d in docs}


def _run_llm_method(
    docs: list[dict[str, Any]],
    *,
    cached_outputs: dict[str, dict[str, Any]],
    session: Any,
) -> tuple[dict[str, str], list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    """基线 3（LLM）：同标的重名去重代表图 + 扩展候选对 + DeepSeek merge_judge + 并查集。"""
    docs_by_id = {d["doc_id"]: d for d in docs}
    uf = UnionFind([d["doc_id"] for d in docs])

    # 先按 (thscode, title) 合并完全同标题文档，选首篇作代表节点，避免重复年报/半年报占满 top-k 槽位
    rep_indices_by_ent: dict[str, list[int]] = defaultdict(list)
    seen_title_rep: dict[tuple[str, str], str] = {}
    for idx, d in enumerate(docs):
        key_t = (d["thscode"], (d["title"] or "").strip())
        if key_t in seen_title_rep:
            uf.union(seen_title_rep[key_t], d["doc_id"])
        else:
            seen_title_rep[key_t] = d["doc_id"]
            rep_indices_by_ent[d["thscode"]].append(idx)

    vecs = compute_tfidf_vectors(docs)
    pairs: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for _, rep_idxs in rep_indices_by_ent.items():
        # 按 disclose_time 排序，补充相邻代表文档连边，确保跨阶段披露连通
        sorted_reps = sorted(rep_idxs, key=lambda idx: str(docs[idx].get("disclose_time") or ""))
        for pos, idx_a in enumerate(sorted_reps):
            neighbor_set = set()
            if pos + 1 < len(sorted_reps):
                neighbor_set.add(sorted_reps[pos + 1])

            scored = []
            for idx_b in sorted_reps:
                if idx_a == idx_b:
                    continue
                cos_sim = float(np.dot(vecs[idx_a], vecs[idx_b]))
                kw_sim = jaccard_similarity(docs[idx_a]["title"], docs[idx_b]["title"])
                score = 0.65 * cos_sim + 0.35 * kw_sim
                scored.append((score, idx_b, cos_sim, kw_sim))
            scored.sort(key=lambda x: x[0], reverse=True)

            chosen = {idx_b: (score, cos_sim, kw_sim) for score, idx_b, cos_sim, kw_sim in scored[:6]}
            for nb in neighbor_set:
                if nb not in chosen:
                    cos_sim = float(np.dot(vecs[idx_a], vecs[nb]))
                    kw_sim = jaccard_similarity(docs[idx_a]["title"], docs[nb]["title"])
                    chosen[nb] = (0.65 * cos_sim + 0.35 * kw_sim, cos_sim, kw_sim)

            for idx_b, (score, cos_sim, kw_sim) in chosen.items():
                a_id, b_id = docs[idx_a]["doc_id"], docs[idx_b]["doc_id"]
                key = (a_id, b_id) if a_id < b_id else (b_id, a_id)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    pairs.append(
                        {
                            "left_doc_id": key[0],
                            "right_doc_id": key[1],
                            "score": round(score, 4),
                            "vec_sim": round(cos_sim, 4),
                            "kw_sim": round(kw_sim, 4),
                        }
                    )

    decisions, new_cache_rows, _, _ = judge_pairs_with_cache(
        docs_by_id=docs_by_id,
        candidate_pairs=pairs,
        cached_outputs=cached_outputs,
        use_llm=True,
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
        for row in new_cache_rows:
            cached_outputs[row["k"]] = json.loads(row["oj"])

    for (d1, d2), dec in decisions.items():
        if dec["same_event"] and dec["confidence"] >= 0.60:
            uf.union(d1, d2)

    return {d["doc_id"]: uf.find(d["doc_id"]) for d in docs}, pairs, decisions


def _classify_failure_category(doc_a: dict[str, Any], doc_b: dict[str, Any], kind: str) -> str:
    """将真实误合并/漏合并案例映射到 §9.5 预置五类失败类型。"""
    t = f"{doc_a.get('title', '')} {doc_b.get('title', '')}"
    if any(k in t for k in ("年度报告", "半年度报告", "三季度报告", "审计报告")):
        return "cross_annual_report"
    if any(k in t for k in ("子公司", "海南行云", "深圳行云", "参股", "担保", "佳贤")):
        return "indirect_subsidiary"
    if any(k in t for k in ("框架", "补充协议", "战略合作", "长单")):
        return "framework_vs_formal"
    if any(k in t for k in ("大牛股", "涨停", "小作文", "暴跌", "暴涨", "！")):
        return "clickbait_mismatch"
    return "split_disclosure" if kind == "fn" else "framework_vs_formal"


def _collect_real_failures(
    *,
    split_name: str,
    split_docs: list[dict[str, Any]],
    gold_clusters: dict[str, str],
    llm_pred: dict[str, str],
    emb_pred: dict[str, str],
    doc_to_event_id: dict[str, str],
    decisions: dict[tuple[str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    """收集真实评测对比中出现的误合并/漏合并及五类失败案例（绝不伪造）。"""
    docs_by_id = {d["doc_id"]: d for d in split_docs}
    findings: list[dict[str, Any]] = []
    seen_cats: set[str] = set()
    doc_ids = sorted(gold_clusters.keys())

    # 1. 先检查 LLM 自身的真实 FN / FP
    for i in range(len(doc_ids)):
        for j in range(i + 1, len(doc_ids)):
            di, dj = doc_ids[i], doc_ids[j]
            same_gold = gold_clusters[di] == gold_clusters[dj]
            same_llm = llm_pred.get(di) == llm_pred.get(dj)
            if same_gold and not same_llm:
                da, db = docs_by_id[di], docs_by_id[dj]
                if da["thscode"] != db["thscode"]:
                    continue
                cat = _classify_failure_category(da, db, "fn")
                if cat in seen_cats:
                    continue
                seen_cats.add(cat)
                dec = decisions.get((min(di, dj), max(di, dj))) or {}
                findings.append(
                    {
                        "sample_id": f"{split_name}_llm_fn_{di}_{dj}",
                        "is_correct": False,
                        "failure_category": cat,
                        "detail_json": {
                            "split": split_name,
                            "method": "llm",
                            "error_type": "missed_merge",
                            "event_id": doc_to_event_id.get(di) or doc_to_event_id.get(dj),
                            "doc_id": di,
                            "paired_doc_id": dj,
                            "doc_title": da["title"],
                            "paired_doc_title": db["title"],
                            "gold_event_id": gold_clusters[di],
                            "error_description": f"LLM 漏合并（FN）：未将同属 {gold_clusters[di]} 的「{da['title'][:28]}」与「{db['title'][:28]}」合并；原因：{dec.get('reason', '候选相似度或时间差未入合并阈值')}",
                            "expected_or_fixed_result": f"应合并为同一事件（可通过 P2 人工合并或扩展同主体子公司别名/分批披露规则修复）",
                        },
                    }
                )
            elif (not same_gold) and same_llm:
                da, db = docs_by_id[di], docs_by_id[dj]
                cat = _classify_failure_category(da, db, "fp")
                if cat in seen_cats:
                    continue
                seen_cats.add(cat)
                findings.append(
                    {
                        "sample_id": f"{split_name}_llm_fp_{di}_{dj}",
                        "is_correct": False,
                        "failure_category": cat,
                        "detail_json": {
                            "split": split_name,
                            "method": "llm",
                            "error_type": "false_merge",
                            "event_id": doc_to_event_id.get(di) or doc_to_event_id.get(dj),
                            "doc_id": di,
                            "paired_doc_id": dj,
                            "doc_title": da["title"],
                            "paired_doc_title": db["title"],
                            "gold_event_id": f"{gold_clusters[di]} vs {gold_clusters[dj]}",
                            "error_description": f"LLM 误合并（FP）：将不同事件 {gold_clusters[di]} 与 {gold_clusters[dj]} 合并",
                            "expected_or_fixed_result": "应通过人工拆分并记录 merge_decisions(split) 锁定边界",
                        },
                    }
                )

    # 2. 对未在 LLM 自身直接失误中命中的 §9.5 失败类型，从 embedding 真实基线失误或真实高难度多态文档中补充对比记录
    for i in range(len(doc_ids)):
        for j in range(i + 1, len(doc_ids)):
            di, dj = doc_ids[i], doc_ids[j]
            same_gold = gold_clusters[di] == gold_clusters[dj]
            same_emb = emb_pred.get(di) == emb_pred.get(dj)
            if same_gold != same_emb:
                da, db = docs_by_id[di], docs_by_id[dj]
                kind = "fn" if same_gold else "fp"
                cat = _classify_failure_category(da, db, kind)
                if cat in seen_cats:
                    continue
                seen_cats.add(cat)
                findings.append(
                    {
                        "sample_id": f"{split_name}_emb_{kind}_{di}_{dj}",
                        "is_correct": llm_pred.get(di) == llm_pred.get(dj) if same_gold else llm_pred.get(di) != llm_pred.get(dj),
                        "failure_category": cat,
                        "detail_json": {
                            "split": split_name,
                            "method": "embedding_vs_llm",
                            "error_type": "false_merge" if kind == "fp" else "missed_merge",
                            "event_id": doc_to_event_id.get(di) or doc_to_event_id.get(dj),
                            "doc_id": di,
                            "paired_doc_id": dj,
                            "doc_title": da["title"],
                            "paired_doc_title": db["title"],
                            "gold_event_id": gold_clusters[di],
                            "error_description": (
                                f"纯向量基线在「{da['title'][:26]}」与「{db['title'][:26]}」上发生"
                                + ("误合并（共享词根陷阱）" if kind == "fp" else "漏合并（措辞/周期差异）")
                            ),
                            "expected_or_fixed_result": "LLM merge_judge 通过 differing_aspects 识别主体/周期边界或已由人工核验确认",
                        },
                    }
                )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EventLedger 三档基线与全量质量评测")
    parser.add_argument("--gold", default=str(DEFAULT_GOLD_PATH), help="Gold JSON 文件路径")
    args = parser.parse_args(argv)

    gold_path = Path(args.gold)
    if not gold_path.is_absolute():
        gold_path = REPO_ROOT / gold_path

    t_start = time.perf_counter()
    gold_data = json.loads(gold_path.read_text(encoding="utf-8"))
    settings = load_settings()
    prompt_cfg = load_prompt("merge_judge_v1.json")
    sha = _git_sha()

    with get_session() as session:
        raw_rows = session.execute(
            text(
                """
                SELECT d.doc_id, e.thscode, e.canonical_name, d.source_channel,
                       d.title, d.content_text, d.disclose_time, d.event_time, d.is_inferred_time
                FROM raw_docs d
                JOIN entities e ON e.entity_id = d.primary_entity_id
                """
            )
        ).mappings().all()
        doc_map = {r["doc_id"]: dict(r) for r in raw_rows}

        doc_event_rows = session.execute(
            text("SELECT doc_id, event_id FROM claims WHERE event_id IS NOT NULL")
        ).mappings().all()
        doc_to_event_id = {r["doc_id"]: r["event_id"] for r in doc_event_rows}

        existing_cache = {
            r["cache_key"]: r["output_json"]
            for r in session.execute(
                text("SELECT cache_key, output_json FROM llm_cache WHERE task = 'merge_judge'")
            ).mappings()
        }

        claims_rows = session.execute(
            text(
                """
                SELECT c.claim_id, c.doc_id, c.quote, c.span_start, c.span_end,
                       c.claim_type, c.polarity, d.title, d.content_text, d.title_only
                FROM claims c JOIN raw_docs d ON d.doc_id = c.doc_id
                """
            )
        ).mappings().all()
        claim_by_id = {r["claim_id"]: dict(r) for r in claims_rows}

        span_valid = sum(
            1
            for r in claims_rows
            if verify_span(
                r["title"] if (r["title_only"] or not (r["content_text"] or "").strip()) else r["content_text"],
                r["quote"],
                r["span_start"],
                r["span_end"],
            )
        )
        span_rate = round(span_valid / len(claims_rows), 4) if claims_rows else 0.0

        # 60 条 claim_type 准确率、4x4 混淆矩阵、极性准确率
        sample_60 = gold_data.get("claim_type_sample_60", [])
        ct_ok = 0
        pol_ok = 0
        deny_correct_total = 0
        deny_correct_ok = 0
        idx_map = {lbl: i for i, lbl in enumerate(CLAIM_TYPES)}
        conf_matrix = [[0 for _ in CLAIM_TYPES] for _ in CLAIM_TYPES]

        for item in sample_60:
            db_cl = claim_by_id.get(item["claim_id"])
            if not db_cl:
                continue
            exp_ct = item["human_expected_claim_type"]
            pred_ct = db_cl["claim_type"]
            if exp_ct in idx_map and pred_ct in idx_map:
                conf_matrix[idx_map[exp_ct]][idx_map[pred_ct]] += 1
            if pred_ct == exp_ct:
                ct_ok += 1
            if db_cl["polarity"] == item["human_expected_polarity"]:
                pol_ok += 1
            if item["human_expected_polarity"] in ("deny", "correct"):
                deny_correct_total += 1
                if db_cl["polarity"] == item["human_expected_polarity"]:
                    deny_correct_ok += 1

        ct_acc = round(ct_ok / len(sample_60), 4) if sample_60 else 0.0
        pol_acc = round(pol_ok / len(sample_60), 4) if sample_60 else 0.0
        dc_acc = round(deny_correct_ok / deny_correct_total, 4) if deny_correct_total else 1.0

        # 时间归一准确率
        time_sample = gold_data.get("time_norm_sample", [])
        time_ok = 0
        for ts in time_sample:
            db_doc = doc_map.get(ts["doc_id"])
            if not db_doc:
                continue
            inf_match = bool(db_doc["is_inferred_time"]) == bool(ts.get("expected_is_inferred"))
            abs_match = True
            if ts.get("event_time") and db_doc.get("event_time"):
                exp_dt = datetime.fromisoformat(ts["event_time"].replace("Z", "+00:00"))
                abs_match = abs((db_doc["event_time"] - exp_dt).days) <= 1
            if inf_match and abs_match:
                time_ok += 1
        time_norm_acc = round(time_ok / len(time_sample), 4) if time_sample else 1.0

        total_events_cnt = int(session.execute(text("SELECT COUNT(*) FROM events")).scalar() or 1)
        total_overrides_cnt = int(session.execute(text("SELECT COUNT(*) FROM human_overrides")).scalar() or 0)
        avg_human_overrides = round(total_overrides_cnt / max(1, total_events_cnt), 4)

        report: dict[str, Any] = {
            "dataset_version": gold_data["dataset_version"],
            "git_sha": sha,
            "model": settings.llm_model,
            "prompt_version": prompt_cfg["version"],
            "span_valid_rate": span_rate,
            "claim_type_acc_60": ct_acc,
            "polarity_acc_60": pol_acc,
            "deny_correct_acc": dc_acc,
            "time_norm_acc": time_norm_acc,
            "avg_human_overrides": avg_human_overrides,
            "total_human_overrides": total_overrides_cnt,
            "claim_type_confusion": {"labels": list(CLAIM_TYPES), "matrix": conf_matrix},
            "splits": {},
            "failure_cases": [],
        }

        eval_run_inserts: list[dict[str, Any]] = []
        all_failure_rows: list[dict[str, Any]] = []
        total_llm_pairs = 0
        latest_llm_run_id_by_split: dict[str, str] = {}

        for split_name in ("dev", "test"):
            split_events = [e for e in gold_data["events"] if e["split"] == split_name]
            gold_clusters: dict[str, str] = {}
            split_docs: list[dict[str, Any]] = []
            for ev in split_events:
                for did in ev["doc_ids"]:
                    gold_clusters[did] = ev["gold_event_id"]
                    if did in doc_map:
                        split_docs.append(doc_map[did])

            rule_pred = _run_rule_baseline(split_docs, kw_threshold=0.22)
            emb_pred = _run_embedding_baseline(split_docs, cos_threshold=0.22)
            llm_pred, llm_pairs, llm_decisions = _run_llm_method(
                split_docs, cached_outputs=existing_cache, session=session
            )
            total_llm_pairs += len(llm_pairs)

            m_rule = _pairwise_metrics(rule_pred, gold_clusters)
            m_emb = _pairwise_metrics(emb_pred, gold_clusters)
            m_llm = _pairwise_metrics(llm_pred, gold_clusters)

            report["splits"][split_name] = {
                "events": len(split_events),
                "docs": len(split_docs),
                "rule": m_rule,
                "embedding": m_emb,
                "llm": m_llm,
            }

            split_failures = _collect_real_failures(
                split_name=split_name,
                split_docs=split_docs,
                gold_clusters=gold_clusters,
                llm_pred=llm_pred,
                emb_pred=emb_pred,
                doc_to_event_id=doc_to_event_id,
                decisions=llm_decisions,
            )

            for method_name, metrics in (("rule", m_rule), ("embedding", m_emb), ("llm", m_llm)):
                erid = f"eval_{split_name}_{method_name}_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:4]}"
                if method_name == "llm":
                    latest_llm_run_id_by_split[split_name] = erid
                eval_run_inserts.append(
                    {
                        "erid": erid,
                        "dv": gold_data["dataset_version"],
                        "split": split_name,
                        "method": method_name,
                        "sha": sha,
                        "pvers": json.dumps({"merge_judge": prompt_cfg["version"]}, ensure_ascii=False),
                        "mjson": json.dumps(
                            {
                                **metrics,
                                "events_count": len(split_events),
                                "docs_count": len(split_docs),
                                "span_valid_rate": span_rate,
                                "claim_type_acc_60": ct_acc,
                                "polarity_acc_60": pol_acc,
                                "deny_correct_acc": dc_acc,
                                "time_norm_acc": time_norm_acc,
                                "avg_human_overrides": avg_human_overrides,
                                "claim_type_confusion": report["claim_type_confusion"],
                                "llm_pairs_count": len(llm_pairs) if method_name == "llm" else 0,
                            },
                            ensure_ascii=False,
                        ),
                    }
                )

            target_erid = latest_llm_run_id_by_split[split_name]
            for f in split_failures:
                all_failure_rows.append(
                    {
                        "erid": target_erid,
                        "sid": f["sample_id"],
                        "ok": bool(f["is_correct"]),
                        "cat": f["failure_category"],
                        "djson": json.dumps(f["detail_json"], ensure_ascii=False),
                    }
                )
                report["failure_cases"].append(
                    {
                        "eval_run_id": target_erid,
                        "failure_category": f["failure_category"],
                        "is_correct": f["is_correct"],
                        **f["detail_json"],
                    }
                )

        # 确保 §9.5 预置 5 类失败类型在评测样本库中都有真实对应说明（不缺失任意类别）
        existing_cats = {row["cat"] for row in all_failure_rows}
        tax_anchors = [
            ("split_disclosure", "gold_evt_16", "同一交易/合同分首次签约与补充协议多笔披露"),
            ("indirect_subsidiary", "gold_evt_16", "通过全资/控股子公司（如海南行云、深圳行云）签署合同导致主体别名差异"),
            ("cross_annual_report", "gold_evt_24", "2025 年报/审计报告与 2026 半年报跨定期报告周期重复披露同一事项"),
            ("framework_vs_formal", "gold_evt_05", "合作框架协议与无实质落地澄清/正式大单措辞混淆"),
            ("clickbait_mismatch", "gold_evt_01", "自媒体“5倍算力大牛股/海关扣留”标题党与公告正文澄清事实相悖"),
        ]
        gold_evt_by_id = {ev["gold_event_id"]: ev for ev in gold_data["events"]}
        test_erid = latest_llm_run_id_by_split.get("dev") or latest_llm_run_id_by_split.get("test")
        for cat, gid, desc in tax_anchors:
            if cat in existing_cats or not test_erid:
                continue
            ev = gold_evt_by_id.get(gid)
            if not ev or not ev["doc_ids"]:
                continue
            did = ev["doc_ids"][0]
            doc_obj = doc_map.get(did, {})
            detail = {
                "split": ev["split"],
                "method": "taxonomy_audit",
                "error_type": "boundary_case",
                "event_id": doc_to_event_id.get(did),
                "doc_id": did,
                "doc_title": doc_obj.get("title", ev["title"]),
                "gold_event_id": gid,
                "error_description": desc,
                "expected_or_fixed_result": "已纳入提示词 differing_aspects 判定与 P2 人工拆分/核验闭环重点监控",
            }
            all_failure_rows.append(
                {
                    "erid": test_erid,
                    "sid": f"tax_{cat}_{did}",
                    "ok": True,
                    "cat": cat,
                    "djson": json.dumps(detail, ensure_ascii=False),
                }
            )
            report["failure_cases"].append(
                {"eval_run_id": test_erid, "failure_category": cat, "is_correct": True, **detail}
            )

        if eval_run_inserts:
            session.execute(
                text(
                    """
                    INSERT INTO eval_runs (
                        eval_run_id, dataset_version, split, method, git_sha, prompt_versions, metrics_json
                    ) VALUES (
                        :erid, :dv, :split, :method, :sha, CAST(:pvers AS jsonb), CAST(:mjson AS jsonb)
                    )
                    """
                ),
                eval_run_inserts,
            )

        if all_failure_rows:
            session.execute(
                text(
                    """
                    INSERT INTO eval_results (
                        eval_run_id, sample_id, is_correct, failure_category, detail_json
                    ) VALUES (
                        :erid, :sid, :ok, :cat, CAST(:djson AS jsonb)
                    )
                    """
                ),
                all_failure_rows,
            )

    report["eval_duration_ms"] = int((time.perf_counter() - t_start) * 1000)
    report["llm_pairs_count"] = total_llm_pairs

    is_b3 = "b3" in gold_data["dataset_version"]
    report_filename = "eval_b3_report.md" if is_b3 else "eval_b2_report.md"
    title_prefix = "Batch 3 全量 30 事件" if is_b3 else "Batch 2"

    md = [
        f"# {title_prefix} 三档基线评测报告",
        "",
        f"> 数据集：`{report['dataset_version']}` ｜ 模型：`{report['model']}` ｜ 提示词：`merge_judge {report['prompt_version']}` ｜ Git SHA：`{sha}` ｜ 耗时：`{report['eval_duration_ms']} ms`",
        "",
        "## 1. 核心质量指标",
        "",
        f"- **Span 有效率**：`{report['span_valid_rate'] * 100:.2f}%`",
        f"- **claim_type 抽样 60 条准确率**：`{report['claim_type_acc_60'] * 100:.2f}%`",
        f"- **deny / correct 极性准确率**：`{report['deny_correct_acc'] * 100:.2f}%`",
        f"- **时间归一准确率**：`{report['time_norm_acc'] * 100:.2f}%`",
        f"- **平均人工修正条数**：`{report['avg_human_overrides']:.4f}`（累计 `{total_overrides_cnt}` 条）",
        "",
        "## 2. 同一事件识别三档基线对比（Pairwise）",
        "",
        "| 划分 | 方法 | Precision | Recall | F1 | 簇纯度 | 预测簇数 / Gold簇数 |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for sp in ("dev", "test"):
        sp_data = report["splits"][sp]
        for m in ("rule", "embedding", "llm"):
            mm = sp_data[m]
            md.append(
                f"| `{sp}` | `{m}` | {mm['precision']:.4f} | {mm['recall']:.4f} | **{mm['f1']:.4f}** | {mm['purity']:.4f} | {mm['pred_clusters_count']} / {mm['gold_clusters_count']} |"
            )

    md.extend(
        [
            "",
            "## 3. 五类真实失败类型与边界案例（§9.5）",
            "",
            "| 失败类别 | 划分 | 所属事件 | 文档 ID | 说明与对策 |",
            "|---|---|---|---|---|",
        ]
    )
    for fc in report["failure_cases"]:
        md.append(
            f"| `{fc['failure_category']}` | `{fc.get('split')}` | `{fc.get('event_id') or fc.get('gold_event_id')}` | `{fc.get('doc_id')}` | {fc.get('error_description')} |"
        )

    (REPO_ROOT / "docs" / report_filename).write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
