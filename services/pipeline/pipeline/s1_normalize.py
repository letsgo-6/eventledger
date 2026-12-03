"""S1 归一阶段：文档簇聚类（转载不升权）、四元组时间推断、实体歧义队列与旧闻标记。"""

from __future__ import annotations

from collections import defaultdict
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from rules.clustering import assign_doc_clusters
from rules.time_norm import infer_event_time


def run_s1_normalize(session: Session, *, run_id: str) -> dict[str, Any]:
    """对 raw_docs 执行簇聚合、时间归一化、旧闻标记与实体歧义入队（批量 SQL）。"""
    rows = session.execute(
        text(
            """
            SELECT d.doc_id, d.primary_entity_id, e.thscode AS ticker, e.canonical_name,
                   d.title, d.content_text, d.url, d.disclose_time, d.fetch_time, d.source_channel
            FROM raw_docs d
            LEFT JOIN entities e ON e.entity_id = d.primary_entity_id
            ORDER BY d.disclose_time ASC NULLS LAST, d.doc_id ASC
            """
        )
    ).mappings().all()

    docs_for_cluster: list[dict[str, Any]] = [
        {
            "doc_id": r["doc_id"],
            "ticker": r["ticker"] or "UNKNOWN",
            "title": r["title"],
            "content_text": r["content_text"] or "",
            "disclose_dt": r["disclose_time"],
        }
        for r in rows
    ]

    clusters = assign_doc_clusters(docs_for_cluster)

    session.execute(text("UPDATE raw_docs SET cluster_id = NULL"))
    session.execute(text("DELETE FROM doc_clusters"))

    if clusters:
        session.execute(
            text(
                """
                INSERT INTO doc_clusters (cluster_id, fingerprint, canonical_title, first_doc_id, doc_count)
                VALUES (:cid, :fp, :title, :fdoc, :cnt)
                """
            ),
            [
                {
                    "cid": cl["cluster_id"],
                    "fp": cl["fingerprint"],
                    "title": cl["canonical_title"],
                    "fdoc": cl["first_doc_id"],
                    "cnt": len(cl["doc_ids"]),
                }
                for cl in clusters
            ],
        )

    doc_cluster_map = {d["doc_id"]: d["cluster_id"] for d in docs_for_cluster}
    inferred_time_count = 0
    reprint_count = 0

    existing_mentions = {
        (m["doc_id"], m["raw_mention"])
        for m in session.execute(text("SELECT doc_id, raw_mention FROM entity_mentions")).mappings()
    }

    demo_aliases: dict[str, list[tuple[str, str]]] = defaultdict(list)
    if any(row["source_channel"].startswith("demo_") for row in rows):
        candidates = session.execute(text(
            """SELECT a.alias, e.canonical_name, e.thscode
               FROM entity_aliases a JOIN entities e ON e.entity_id = a.entity_id
               WHERE a.is_ambiguous AND e.thscode LIKE 'DEMO%'
               ORDER BY e.thscode"""
        )).mappings()
        for candidate in candidates:
            name = candidate["canonical_name"]
            demo_aliases[candidate["alias"]].append((name.removesuffix("（虚构）"), f"{name} ({candidate['thscode']})"))

    doc_updates: list[dict[str, Any]] = []
    mention_inserts: list[dict[str, Any]] = []

    for r in rows:
        doc_id = r["doc_id"]
        cid = doc_cluster_map[doc_id]
        text_body = f"{r['title']}\n{r['content_text'] or ''}"
        event_dt, is_inferred = infer_event_time(text_body, r["disclose_time"])
        if is_inferred:
            inferred_time_count += 1

        is_reprint = False
        if "19700122" in (r["url"] or ""):
            is_reprint = True
        elif event_dt is not None and r["disclose_time"] is not None:
            if (r["disclose_time"] - event_dt).days > 180 and r["source_channel"] == "ifind_news":
                is_reprint = True
        if is_reprint:
            reprint_count += 1

        doc_updates.append(
            {
                "did": doc_id,
                "cid": cid,
                "evt": event_dt.isoformat() if event_dt else None,
                "inf": is_inferred,
                "rep": is_reprint,
            }
        )

        if r["source_channel"].startswith("demo_"):
            unresolved = {
                alias: [label for _, label in candidates]
                for alias, candidates in demo_aliases.items()
                if len(candidates) > 1 and alias in text_body
                and not any(name in text_body for name, _ in candidates)
            }
        elif "曙光" in text_body and "中科曙光" not in text_body:
            unresolved = {"曙光": ["中科曙光(603019.SH)", "曙光股份(600303.SH)"]}
        else:
            unresolved = {}

        for alias, candidates in unresolved.items():
            if (doc_id, alias) not in existing_mentions:
                mention_inserts.append({"did": doc_id, "alias": alias, "cands": json.dumps(candidates, ensure_ascii=False)})
                existing_mentions.add((doc_id, alias))

    if doc_updates:
        session.execute(
            text(
                """
                UPDATE raw_docs AS d
                SET cluster_id = v.cid,
                    event_time = v.evt,
                    is_inferred_time = v.inf,
                    is_reprint = v.rep
                FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(
                    did TEXT,
                    cid TEXT,
                    evt TIMESTAMPTZ,
                    inf BOOLEAN,
                    rep BOOLEAN
                )
                WHERE d.doc_id = v.did
                """
            ),
            {"rows_json": json.dumps(doc_updates, ensure_ascii=False)},
        )

    if mention_inserts:
        session.execute(
            text(
                """
                INSERT INTO entity_mentions (doc_id, raw_mention, candidate_entity_ids, status)
                VALUES (:did, :alias, CAST(:cands AS jsonb), 'unresolved')
                """
            ),
            mention_inserts,
        )

    return {
        "status": "ok",
        "docs_normalized": len(rows),
        "clusters_created": len(clusters),
        "inferred_times": inferred_time_count,
        "reprints_flagged": reprint_count,
        "ambiguous_mentions_queued": len(mention_inserts),
    }
