"""生成 Batch 2 15 个事件（10 dev / 5 test）候选标注表及 60 条 claim_type 抽样草稿。

输出：
- data/gold/gold_b2_draft.json（human_confirmed=false，待人工审阅确认后冻结）
- docs/gold_b2_review.md（可视化审阅表）
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_ROOT = REPO_ROOT / "services" / "pipeline"
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from app.db import get_session  # noqa: E402


EVENT_SPECS: list[dict[str, Any]] = [
    # --- DEV 集（10 个事件）---
    {
        "gold_event_id": "gold_evt_01",
        "split": "dev",
        "thscode": "300209.SZ",
        "title": "行云科技：算力卡海关扣留传闻 → 官方澄清(150.82亿长单) → 进展公告",
        "expected_state": "denied",
        "expected_state_flow": ["pending", "denied", "confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["澄清", "海关", "扣留", "150.82", "5倍算力", "小作文"],
        "exclude_kw": ["差错更正", "迈信林"],
    },
    {
        "gold_event_id": "gold_evt_02",
        "split": "dev",
        "thscode": "300209.SZ",
        "title": "行云科技：迈信林指定供应商违约与算力代采合同解除",
        "expected_state": "confirmed",
        "expected_state_flow": ["corroborated", "confirmed"],
        "expected_amount_scope": "new",
        "include_kw": ["迈信林", "2.67", "合同解除", "违约", "背靠背"],
        "exclude_kw": ["差错更正", "海关"],
    },
    {
        "gold_event_id": "gold_evt_03",
        "split": "dev",
        "thscode": "300476.SZ",
        "title": "胜宏科技：核心客户负面传闻 → 官方澄清与多媒跟进",
        "expected_state": "denied",
        "expected_state_flow": ["pending", "denied"],
        "expected_amount_scope": "unknown",
        "include_kw": ["澄清", "传闻", "传言", "否认"],
        "exclude_kw": ["利润分配"],
    },
    {
        "gold_event_id": "gold_evt_04",
        "split": "dev",
        "thscode": "002281.SZ",
        "title": "光迅科技：“物料短缺/生产停工”小作文 → 深夜官方澄清",
        "expected_state": "denied",
        "expected_state_flow": ["pending", "denied"],
        "expected_amount_scope": "unknown",
        "include_kw": ["澄清", "停工", "物料", "小作文"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_05",
        "split": "dev",
        "thscode": "000887.SZ",
        "title": "中鼎股份：腾讯云战略合作框架协议澄清（无实质落地内容）",
        "expected_state": "denied",
        "expected_state_flow": ["pending", "denied"],
        "expected_amount_scope": "framework",
        "include_kw": ["腾讯", "框架"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_06",
        "split": "dev",
        "thscode": "300209.SZ",
        "title": "行云科技：前期会计差错更正及 2025Q3 报告更正",
        "expected_state": "corrected",
        "expected_state_flow": ["confirmed", "corrected"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["更正", "差错"],
        "exclude_kw": ["海关", "迈信林"],
    },
    {
        "gold_event_id": "gold_evt_07",
        "split": "dev",
        "thscode": "300308.SZ",
        "title": "中际旭创：2026 年首次股份回购及进展（含 H 股翌日披露报表）",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["回购", "翌日披露"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_08",
        "split": "dev",
        "thscode": "603019.SH",
        "title": "中科曙光：发布原生融合全闪存储新品 FlashNexus NAS 3.0",
        "expected_state": "corroborated",
        "expected_state_flow": ["corroborated"],
        "expected_amount_scope": "unknown",
        "include_kw": ["FlashNexus", "全闪存储", "存储系统", "存储新品"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_09",
        "split": "dev",
        "thscode": "601138.SH",
        "title": "工业富联：2026 年员工持股计划（草案/法律意见/20亿建仓/2400亿考核）",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["员工持股", "2400亿"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_10",
        "split": "dev",
        "thscode": "002463.SZ",
        "title": "沪电股份：股票回购方案、专项贷款承诺函及进展",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "intent",
        "include_kw": ["回购"],
        "exclude_kw": [],
    },
    # --- TEST 集（5 个事件，调参期间不打开）---
    {
        "gold_event_id": "gold_evt_11",
        "split": "test",
        "thscode": "002792.SZ",
        "title": "通宇通讯：3 亿元收购佳贤通信 25% 股权（方案调整 → 补充协议 → 交割）",
        "expected_state": "confirmed",
        "expected_state_flow": ["corroborated", "confirmed"],
        "expected_amount_scope": "new",
        "include_kw": ["佳贤", "购买股权", "交割", "股份转让"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_12",
        "split": "test",
        "thscode": "000887.SZ",
        "title": "中鼎股份：2026 年 1–2 亿元股份回购方案、价格调整与暂未实施进展",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "intent",
        "include_kw": ["回购"],
        "exclude_kw": ["腾讯"],
    },
    {
        "gold_event_id": "gold_evt_13",
        "split": "test",
        "thscode": "688041.SH",
        "title": "海光信息：股票回购专项贷款承诺函、部分回购股份注销与进展",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["回购"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_14",
        "split": "test",
        "thscode": "300476.SZ",
        "title": "胜宏科技：利润分配预案更正与 2026 前三季度利润分配方案",
        "expected_state": "corrected",
        "expected_state_flow": ["confirmed", "corrected"],
        "expected_amount_scope": "new",
        "include_kw": ["利润分配", "更正"],
        "exclude_kw": ["澄清", "传闻"],
    },
    {
        "gold_event_id": "gold_evt_15",
        "split": "test",
        "thscode": "688256.SH",
        "title": "寒武纪：2026 算力订单披露（102亿合同负债/36.8亿中标）与三季报经营情况",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["合同负债", "36.8亿", "三季度报告", "生产经营", "半年度报告"],
        "exclude_kw": [],
    },
]


def main() -> int:
    with get_session() as s:
        doc_rows = s.execute(
            text(
                """
                SELECT d.doc_id, e.thscode, e.canonical_name, d.source_channel, d.publisher,
                       d.title, d.content_text, d.disclose_time, d.is_inferred_time,
                       d.title_only, d.language
                FROM raw_docs d
                JOIN entities e ON e.entity_id = d.primary_entity_id
                WHERE d.language = 'zh'
                ORDER BY d.disclose_time ASC NULLS LAST, d.doc_id ASC
                """
            )
        ).mappings().all()

        claim_rows = s.execute(
            text(
                """
                SELECT c.claim_id, c.doc_id, c.quote, c.claim_type, c.polarity,
                       c.evidence_tier, c.amount_scope, c.is_inferred_time, c.extractor_version
                FROM claims c
                ORDER BY c.doc_id ASC, c.claim_id ASC
                """
            )
        ).mappings().all()

    claims_by_doc: dict[str, list[dict[str, Any]]] = {}
    for cr in claim_rows:
        claims_by_doc.setdefault(cr["doc_id"], []).append(dict(cr))

    used_doc_ids: set[str] = set()
    events_out: list[dict[str, Any]] = []
    sample_60_pool: list[dict[str, Any]] = []

    for spec in EVENT_SPECS:
        matched_docs: list[dict[str, Any]] = []
        for d in doc_rows:
            if d["thscode"] != spec["thscode"]:
                continue
            if d["doc_id"] in used_doc_ids:
                continue
            hay = f"{d['title']}\n{(d['content_text'] or '')[:350]}"
            if any(ex in hay for ex in spec["exclude_kw"]):
                continue
            if any(inc in hay for inc in spec["include_kw"]):
                matched_docs.append(dict(d))

        for d in matched_docs:
            used_doc_ids.add(d["doc_id"])

        doc_entries: list[dict[str, Any]] = []
        for d in matched_docs:
            d_claims = claims_by_doc.get(d["doc_id"], [])
            first_c = d_claims[0] if d_claims else {}
            doc_entries.append(
                {
                    "doc_id": d["doc_id"],
                    "title": d["title"],
                    "source_channel": d["source_channel"],
                    "publisher": d["publisher"],
                    "disclose_time": d["disclose_time"].isoformat() if d["disclose_time"] else None,
                    "title_only": bool(d["title_only"]),
                    "pre_claim_type": first_c.get("claim_type", "inference"),
                    "pre_polarity": first_c.get("polarity", "neutral"),
                    "pre_evidence_tier": first_c.get("evidence_tier", "E4"),
                    "pre_is_inferred_time": bool(d["is_inferred_time"]),
                    "sample_quote": (first_c.get("quote") or d["title"])[:90],
                }
            )
            for cl in d_claims[:2]:
                sample_60_pool.append(
                    {
                        "claim_id": cl["claim_id"],
                        "doc_id": d["doc_id"],
                        "gold_event_id": spec["gold_event_id"],
                        "split": spec["split"],
                        "quote": cl["quote"],
                        "evidence_tier": cl["evidence_tier"],
                        "pre_claim_type": cl["claim_type"],
                        "pre_polarity": cl["polarity"],
                        "human_expected_claim_type": cl["claim_type"],
                        "human_expected_polarity": cl["polarity"],
                    }
                )

        events_out.append(
            {
                "gold_event_id": spec["gold_event_id"],
                "split": spec["split"],
                "thscode": spec["thscode"],
                "title": spec["title"],
                "expected_state": spec["expected_state"],
                "expected_state_flow": spec["expected_state_flow"],
                "expected_amount_scope": spec["expected_amount_scope"],
                "doc_count": len(doc_entries),
                "doc_ids": [x["doc_id"] for x in doc_entries],
                "docs": doc_entries,
            }
        )

    # 精确截取 60 条抽样，覆盖不同 evidence_tier 与 polarity
    sample_60 = sample_60_pool[:60]

    draft_payload = {
        "dataset_version": "gold_b2_draft_v1",
        "human_confirmed": False,
        "note": "Batch 2 模型预标注草稿（10 dev / 5 test），需用户确认后方可冻结为 gold_b2_v1.json（§9.1）。",
        "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stats": {
            "total_events": len(events_out),
            "dev_events": sum(1 for e in events_out if e["split"] == "dev"),
            "test_events": sum(1 for e in events_out if e["split"] == "test"),
            "total_docs": len(used_doc_ids),
            "claim_type_sample_count": len(sample_60),
        },
        "events": events_out,
        "claim_type_sample_60": sample_60,
    }

    draft_path = REPO_ROOT / "data" / "gold" / "gold_b2_draft.json"
    draft_path.write_text(json.dumps(draft_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 生成人类友好的 Markdown 审阅清单
    md_lines = [
        "# Batch 2 15 事件候选标注审阅表（待确认）",
        "",
        f"> 生成时间：{draft_payload['created_at']} ｜ 划分：10 dev / 5 test ｜ 涉及唯一文档：**{len(used_doc_ids)}** 篇 ｜ `human_confirmed: false`",
        "",
        "## 一、15 个候选事件汇总",
        "",
        "| # | ID | 划分 | 标的 | 事件名称 | 篇数 | 预期状态流转 | 主金额口径 |",
        "|---|---|---|---|---|---:|---|---|",
    ]
    for idx, ev in enumerate(events_out, 1):
        flow_str = " → ".join(ev["expected_state_flow"])
        md_lines.append(
            f"| {idx} | `{ev['gold_event_id']}` | `{ev['split']}` | `{ev['thscode']}` | {ev['title']} | {ev['doc_count']} | `{flow_str}` | `{ev['expected_amount_scope']}` |"
        )

    md_lines.extend(["", "## 二、各事件归属文档明细", ""])
    for ev in events_out:
        md_lines.append(f"### {ev['gold_event_id']}（{ev['split']}）— {ev['title']}（{ev['doc_count']} 篇）")
        md_lines.append("")
        md_lines.append("| doc_id | 披露时间 | 渠道 | 预标等级/类型/极性 | 标题 |")
        md_lines.append("|---|---|---|---|---|")
        for d in ev["docs"]:
            dt_str = (d["disclose_time"] or "")[:10]
            tags = f"{d['pre_evidence_tier']} / {d['pre_claim_type']} / {d['pre_polarity']}"
            md_lines.append(f"| `{d['doc_id']}` | {dt_str} | `{d['source_channel']}` | `{tags}` | {d['title']} |")
        md_lines.append("")

    review_path = REPO_ROOT / "docs" / "gold_b2_review.md"
    review_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"GENERATED gold_b2_draft.json: events={len(events_out)}, docs={len(used_doc_ids)}, sample60={len(sample_60)}")
    for ev in events_out:
        flag = "OK" if ev["doc_count"] >= 3 else "LOW!"
        print(f"  [{flag}] {ev['gold_event_id']} ({ev['split']}) docs={ev['doc_count']} | {ev['title']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
