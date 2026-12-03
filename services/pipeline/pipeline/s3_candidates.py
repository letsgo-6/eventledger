"""S3 候选对生成阶段：基于 TF-IDF 字符向量 + 同标的 + 时间窗 + 关键词生成候选对。

不依赖外部 Embedding API，利用 numpy 在内存高速计算余弦相似度；
支持 FAULT_PROFILE=EMBEDDING_UNAVAILABLE 降级为纯关键词 Jaccard 并标记 degraded。
"""

from __future__ import annotations

from collections import Counter, defaultdict
import math
import os
import re
from typing import Any

import numpy as np

from rules.clustering import jaccard_similarity

_CLEAN_RE = re.compile(r"[^\w\u4e00-\u9fff]+")


def _char_ngrams(text: str) -> list[str]:
    clean = _CLEAN_RE.sub("", text.lower())
    if len(clean) < 2:
        return [clean] if clean else []
    grams = [clean[i : i + 2] for i in range(len(clean) - 1)]
    if len(clean) >= 3:
        grams.extend(clean[i : i + 3] for i in range(len(clean) - 2))
    return grams


def compute_tfidf_vectors(docs: list[dict[str, Any]]) -> np.ndarray:
    """计算文档集合的 L2 归一化 TF-IDF 稠密向量矩阵（仅用于内存候选对与基线 2）。"""
    n_docs = len(docs)
    if n_docs == 0:
        return np.zeros((0, 1), dtype=np.float32)

    tokenized: list[Counter[str]] = []
    df: Counter[str] = Counter()
    for d in docs:
        sig = f"{d.get('title', '')} {d.get('title', '')} {(d.get('content_text') or '')[:260]}"
        grams = _char_ngrams(sig)
        cnt = Counter(grams)
        tokenized.append(cnt)
        for g in cnt:
            df[g] += 1

    # 限制词表大小在 4096 维以内，保留高区分度 n-gram
    vocab = [term for term, _ in df.most_common(4096)]
    term_to_idx = {t: i for i, t in enumerate(vocab)}
    mat = np.zeros((n_docs, len(vocab)), dtype=np.float32)

    for row_idx, cnt in enumerate(tokenized):
        for term, tf in cnt.items():
            col_idx = term_to_idx.get(term)
            if col_idx is not None:
                idf = math.log((n_docs + 1.0) / (df[term] + 1.0)) + 1.0
                mat[row_idx, col_idx] = (1.0 + math.log(tf)) * idf

    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return mat / norms


def generate_candidate_pairs(
    docs: list[dict[str, Any]],
    *,
    top_k: int = 8,
    window_days: int = 120,
    min_sim: float = 0.08,
    fault_profile: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """为同一标的生成 top-k 候选文档对。返回 (candidate_pairs, embedding_degraded)。"""
    active_fault = (fault_profile or os.environ.get("FAULT_PROFILE") or "").strip().upper()
    emb_degraded = active_fault == "EMBEDDING_UNAVAILABLE"

    if len(docs) < 2:
        return [], emb_degraded

    vecs = None if emb_degraded else compute_tfidf_vectors(docs)

    by_entity: dict[str, list[int]] = defaultdict(list)
    for idx, d in enumerate(docs):
        ent = str(d.get("primary_entity_id") or d.get("thscode") or "unknown")
        by_entity[ent].append(idx)

    pair_scores: dict[tuple[str, str], dict[str, Any]] = {}

    for _, indices in by_entity.items():
        for i_pos, idx_a in enumerate(indices):
            doc_a = docs[idx_a]
            scored_neighbors: list[tuple[float, int, float, float]] = []
            for idx_b in indices:
                if idx_a == idx_b:
                    continue
                doc_b = docs[idx_b]
                dt_a = doc_a.get("disclose_time")
                dt_b = doc_b.get("disclose_time")
                if dt_a is not None and dt_b is not None:
                    if abs((dt_a - dt_b).days) > window_days:
                        continue

                kw_sim = jaccard_similarity(
                    f"{doc_a.get('title', '')} {(doc_a.get('content_text') or '')[:160]}",
                    f"{doc_b.get('title', '')} {(doc_b.get('content_text') or '')[:160]}",
                )
                vec_sim = float(np.dot(vecs[idx_a], vecs[idx_b])) if vecs is not None else 0.0
                combined = kw_sim if emb_degraded else (0.65 * vec_sim + 0.35 * kw_sim)
                if combined >= min_sim:
                    scored_neighbors.append((combined, idx_b, vec_sim, kw_sim))

            scored_neighbors.sort(key=lambda x: x[0], reverse=True)
            for combined, idx_b, vec_sim, kw_sim in scored_neighbors[:top_k]:
                a_id = docs[idx_a]["doc_id"]
                b_id = docs[idx_b]["doc_id"]
                key = (a_id, b_id) if a_id < b_id else (b_id, a_id)
                if key not in pair_scores:
                    pair_scores[key] = {
                        "left_doc_id": key[0],
                        "right_doc_id": key[1],
                        "left_idx": idx_a if a_id < b_id else idx_b,
                        "right_idx": idx_b if a_id < b_id else idx_a,
                        "score": round(combined, 4),
                        "vec_sim": round(vec_sim, 4),
                        "kw_sim": round(kw_sim, 4),
                    }

    pairs = sorted(pair_scores.values(), key=lambda x: x["score"], reverse=True)
    return pairs, emb_degraded
