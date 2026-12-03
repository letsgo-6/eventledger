"""文档簇聚类（转载不升权）、动作码分类与规则基线事件聚合（§5.3–§5.6）。"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import hashlib
import re
from typing import Any

_TIER_RANK = {"E1": 1, "E2": 2, "E3": 3, "E4": 4, "E5": 5}
_CREDIBILITY_RANK = {"high": 1, "medium": 2, "low": 3}

_PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+")


def _bigrams(text: str) -> set[str]:
    clean = _PUNCT_RE.sub("", text.lower())
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def jaccard_similarity(a: str, b: str) -> float:
    sa, sb = _bigrams(a), _bigrams(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def assign_doc_clusters(docs: list[dict[str, Any]], sim_threshold: float = 0.45) -> list[dict[str, Any]]:
    """把同一标的、14 天内高相似报道/转载/改写聚为同一 doc_cluster。

    注意：同一素材的媒体改写与转载入同一簇，独立来源计数按簇计，绝不叠加升权。
    """
    clusters: list[dict[str, Any]] = []
    by_ticker: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for doc in docs:
        ticker = doc.get("ticker") or "UNKNOWN"
        text_sig = f"{doc.get('title', '')} {doc.get('content_text', '')[:220]}"
        matched_cluster: dict[str, Any] | None = None

        for cl in by_ticker[ticker]:
            # 同日/近 14 天内的同主题澄清或高相似文本入同簇
            d1: datetime | None = doc.get("disclose_dt")
            d2: datetime | None = cl.get("disclose_dt")
            within_window = True
            if d1 is not None and d2 is not None:
                within_window = abs((d1 - d2).days) <= 14
            if not within_window:
                continue

            sim = jaccard_similarity(text_sig, cl["sample_sig"])
            both_clarify = ("澄清" in doc.get("title", "") and "澄清" in cl["canonical_title"])
            if sim >= sim_threshold or (both_clarify and jaccard_similarity(doc.get("title", ""), cl["canonical_title"]) >= 0.28):
                matched_cluster = cl
                break

        if matched_cluster is None:
            fp = hashlib.sha1(f"{ticker}:{text_sig[:80]}".encode("utf-8")).hexdigest()[:16]
            cid = f"clu_{len(clusters) + 1:04d}"
            matched_cluster = {
                "cluster_id": cid,
                "fingerprint": fp,
                "canonical_title": doc.get("title", ""),
                "first_doc_id": doc.get("doc_id"),
                "disclose_dt": doc.get("disclose_dt"),
                "sample_sig": text_sig,
                "doc_ids": [],
            }
            clusters.append(matched_cluster)
            by_ticker[ticker].append(matched_cluster)

        matched_cluster["doc_ids"].append(doc["doc_id"])
        doc["cluster_id"] = matched_cluster["cluster_id"]

    return clusters


def classify_action_code(title: str, text: str) -> str:
    """将文本映射为受控动作码，用于规则归并基线与候选对收紧。"""
    combined = f"{title}\n{text[:400]}"
    if any(k in combined for k in ("澄清", "传闻", "传言", "辟谣", "不属实", "小作文")):
        return "rumor_clarify"
    if any(k in combined for k in ("更正", "差错更正", "追溯调整", "追溯重述")):
        return "correction"
    if any(k in combined for k in ("框架", "战略合作", "协议", "合同", "中标", "订单")):
        return "contract_framework"
    if any(k in combined for k in ("业绩预告", "年度报告", "季度报告", "经营数据", "净利润", "利润分配")):
        return "earnings"
    if any(k in combined for k in ("回购", "增资", "向特定对象发行", "股权激励", "投资", "工商变更")):
        return "capital_op"
    if any(k in combined for k in ("固态", "量产", "发布", "算力", "光模块", "存储")):
        return "product_tech"
    return "general"


def best_tier(tiers: list[str]) -> str:
    valid = [t for t in tiers if t in _TIER_RANK]
    if not valid:
        return "E5"
    return min(valid, key=lambda t: _TIER_RANK[t])


def compute_event_state(claims: list[dict[str, Any]], open_conflict_count: int = 0) -> str:
    """§5.4 状态机（规则化，先命中先返回）：disputed > denied > corrected > confirmed > corroborated > pending。"""
    if open_conflict_count > 0:
        return "disputed"

    e12_deny = any(c.get("evidence_tier") in ("E1", "E2") and c.get("polarity") == "deny" for c in claims)
    e12_correct = any(c.get("evidence_tier") in ("E1", "E2") and c.get("polarity") == "correct" for c in claims)
    if e12_deny and e12_correct:
        return "disputed"
    if e12_deny:
        return "denied"
    if e12_correct:
        return "corrected"

    has_quant_e1 = any(
        c.get("evidence_tier") == "E1" and (c.get("amount_decimal") is not None or c.get("has_quant"))
        for c in claims
    )
    if has_quant_e1:
        return "confirmed"

    e1_any = any(c.get("evidence_tier") == "E1" for c in claims)
    independent_e13_clusters = {
        c.get("cluster_id")
        for c in claims
        if c.get("evidence_tier") in ("E1", "E2", "E3") and c.get("cluster_id")
    }
    if e1_any or len(independent_e13_clusters) >= 2:
        return "corroborated"

    return "pending"


def compute_credibility(
    claims: list[dict[str, Any]],
    open_conflict_count: int,
    resolved_conflict_count: int,
    degraded: bool,
) -> str:
    """§5.6 credibility 规则矩阵。"""
    if degraded or not claims:
        return "low"

    tiers = [c.get("evidence_tier") for c in claims if c.get("evidence_tier")]
    top_tier = best_tier(tiers)
    has_quant_e1 = any(
        c.get("evidence_tier") == "E1" and (c.get("amount_decimal") is not None or c.get("has_quant"))
        for c in claims
    )
    independent_clusters = {c.get("cluster_id") for c in claims if c.get("cluster_id")}

    if has_quant_e1 and open_conflict_count == 0 and len(independent_clusters) >= 1:
        return "high"
    if top_tier in ("E1", "E2") or len({c.get("cluster_id") for c in claims if c.get("evidence_tier") == "E3"}) >= 2 or resolved_conflict_count > 0:
        return "medium"
    return "low"


def build_rule_one_liner(entity_name: str, action_code: str, state: str, claims: list[dict[str, Any]]) -> str:
    """规则版一句话结论（同时作 LLM 不可用时的降级兜底）。"""
    action_label = {
        "rumor_clarify": "市场传闻与官方澄清事件",
        "correction": "披露更正与数据调整事件",
        "contract_framework": "合作框架与订单推进事件",
        "earnings": "业绩预告与经营披露事件",
        "capital_op": "资本运作与回购增资事件",
        "product_tech": "产品研发与业务进展事件",
        "general": "公开披露与市场资讯事件",
    }.get(action_code, "公开披露事件")

    state_label = {
        "denied": "已被官方 E1/E2 否认或澄清不实",
        "corrected": "已有官方更正公告替代此前口径",
        "confirmed": "已有含量化要素的一手监管披露确认",
        "corroborated": "已获多方独立信源或一手披露印证",
        "disputed": "存在未解决事实冲突，待进一步核实",
        "pending": "当前仅有市场传闻或二手线索，尚未获一手证实",
    }.get(state, "状态待定")

    return f"{entity_name}{action_label}：{state_label}（共采信 {len(claims)} 条可回溯断言）。"
