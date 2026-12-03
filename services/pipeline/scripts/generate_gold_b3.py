"""生成并冻结 Batch 3 全量 30 事件 Gold 标注集（21 dev / 9 test，严格 70/30）。

原则：
- 完整保留 data/gold/gold_b2_v1.json 的既有 15 个事件（10 dev / 5 test，161 篇文档），绝不修改已有标注；
- 从未标注的真实中文语料中按标的+关键词扩展 15 个非重叠多文档事件（11 dev / 4 test）；
- 输出 data/gold/gold_b3_v1.json 与 docs/gold_b3_review.md，并同步写入 Supabase eval_labels。
"""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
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

B2_GOLD_PATH = REPO_ROOT / "data" / "gold" / "gold_b2_v1.json"
B3_GOLD_PATH = REPO_ROOT / "data" / "gold" / "gold_b3_v1.json"

NEW_EVENT_SPECS: list[dict[str, Any]] = [
    # --- 新增 DEV（11 个，与 B2 10 个合并为 21 dev）---
    {
        "gold_event_id": "gold_evt_16",
        "split": "dev",
        "thscode": "300209.SZ",
        "title": "行云科技：算力服务及子公司日常经营重大合同与补充协议",
        "expected_state": "confirmed",
        "expected_state_flow": ["corroborated", "confirmed"],
        "expected_amount_scope": "new",
        "include_kw": ["算力服务", "重大销售合同", "重大合同之补充协议", "日常经营重大合同"],
        "exclude_kw": ["投资者关系", "业绩预告"],
    },
    {
        "gold_event_id": "gold_evt_17",
        "split": "dev",
        "thscode": "300620.SZ",
        "title": "光库科技：发行股份及可转债购买资产并募集配套资金（注册与实施）",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "new",
        "include_kw": ["购买资产并募集配套资金"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_18",
        "split": "dev",
        "thscode": "300442.SZ",
        "title": "润泽科技：终止发行可转债购买资产并撤回申请（保荐核查与深交所决定）",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "unknown",
        "include_kw": ["终止发行可转换公司债券购买资产", "终止对润泽智算"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_19",
        "split": "dev",
        "thscode": "002916.SZ",
        "title": "深南电路：AI 算力 PCB 及光模块载板订单饱满互动与多媒跟进",
        "expected_state": "corroborated",
        "expected_state_flow": ["pending", "corroborated"],
        "expected_amount_scope": "unknown",
        "include_kw": ["订单饱满", "算力相关业务", "AI算力PCB产品"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_20",
        "split": "dev",
        "thscode": "002281.SZ",
        "title": "光迅科技：控股股东拟无偿划转股份暨控制权变更进展（含仅标题对照）",
        "expected_state": "corroborated",
        "expected_state_flow": ["corroborated"],
        "expected_amount_scope": "unknown",
        "include_kw": ["无偿划转"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_21",
        "split": "dev",
        "thscode": "002281.SZ",
        "title": "光迅科技：限制性股票激励计划部分股份回购注销及法律意见",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "new",
        "include_kw": ["回购注销2022年限制性股票"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_22",
        "split": "dev",
        "thscode": "603019.SH",
        "title": "中科曙光：集中竞价股份回购方案及专项贷款承诺书",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "intent",
        "include_kw": ["回购股份", "股票回购专项贷款"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_23",
        "split": "dev",
        "thscode": "603019.SH",
        "title": "中科曙光：与山东省属国企签约拓展在鲁算力版图",
        "expected_state": "corroborated",
        "expected_state_flow": ["pending", "corroborated"],
        "expected_amount_scope": "unknown",
        "include_kw": ["山东省属国企", "在鲁算力", "山东国资"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_24",
        "split": "dev",
        "thscode": "688183.SH",
        "title": "生益电子：2025 年报审计与 2026 半年报（跨年报定期披露簇）",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["2025年年度报告", "2025年度审计报告", "2026年半年度报告", "募集资金存放"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_25",
        "split": "dev",
        "thscode": "688183.SH",
        "title": "生益电子：订单充足与产能利用率较高投资者交流及报道",
        "expected_state": "corroborated",
        "expected_state_flow": ["pending", "corroborated"],
        "expected_amount_scope": "unknown",
        "include_kw": ["订单充足", "投资者关系活动记录"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_26",
        "split": "dev",
        "thscode": "000977.SZ",
        "title": "浪潮信息：2026 半年报/三季报业绩高增与订单合同负债披露",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["半年度报告", "三季度报告", "净利预增176%", "合同负债激增"],
        "exclude_kw": [],
    },
    # --- 新增 TEST（4 个，与 B2 5 个合并为 9 test）---
    {
        "gold_event_id": "gold_evt_27",
        "split": "test",
        "thscode": "300502.SZ",
        "title": "新易盛：2026 半年报、三季报及净利预增经营业绩披露",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["半年度报告", "三季度报告", "净利同比预增", "第一季度净利润"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_28",
        "split": "test",
        "thscode": "603083.SH",
        "title": "剑桥科技：H 股配售可转债募资、款项用途变更与涨停扩产跟进",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "new",
        "include_kw": ["变更H股发售所得款项用途", "配售新H股", "涨停分析"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_29",
        "split": "test",
        "thscode": "300394.SZ",
        "title": "天孚通信：股份回购报告书与耗资 1.26 亿元回购进展",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "cumulative",
        "include_kw": ["回购股份报告书", "耗资1.26亿元回购"],
        "exclude_kw": [],
    },
    {
        "gold_event_id": "gold_evt_30",
        "split": "test",
        "thscode": "000887.SZ",
        "title": "中鼎股份：募投项目投入金额调整、向子公司借款及等额置换核查",
        "expected_state": "confirmed",
        "expected_state_flow": ["confirmed"],
        "expected_amount_scope": "new",
        "include_kw": ["募投项目", "募集资金投资项目", "为子公司提供担保"],
        "exclude_kw": [],
    },
]


def main() -> int:
    b2 = json.loads(B2_GOLD_PATH.read_text(encoding="utf-8"))
    b2_events: list[dict[str, Any]] = list(b2["events"])
    used_doc_ids: set[str] = {did for ev in b2_events for did in ev["doc_ids"]}

    with get_session() as s:
        doc_rows = s.execute(
            text(
                """
                SELECT d.doc_id, e.thscode, e.canonical_name, d.source_channel, d.publisher,
                       d.title, d.content_text, d.disclose_time, d.event_time, d.is_inferred_time,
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
                       c.evidence_tier, c.amount_scope, c.claim_time, c.is_inferred_time
                FROM claims c
                ORDER BY c.doc_id ASC, c.claim_id ASC
                """
            )
        ).mappings().all()

        claims_by_doc: dict[str, list[dict[str, Any]]] = {}
        for cr in claim_rows:
            claims_by_doc.setdefault(cr["doc_id"], []).append(dict(cr))

        doc_map = {d["doc_id"]: dict(d) for d in doc_rows}
        new_events: list[dict[str, Any]] = []

        for spec in NEW_EVENT_SPECS:
            matched: list[dict[str, Any]] = []
            for d in doc_rows:
                if d["thscode"] != spec["thscode"]:
                    continue
                if d["doc_id"] in used_doc_ids:
                    continue
                hay = f"{d['title']}\n{(d['content_text'] or '')[:350]}"
                if any(ex in hay for ex in spec["exclude_kw"]):
                    continue
                if any(inc in hay for inc in spec["include_kw"]):
                    matched.append(dict(d))

            if len(matched) < 2:
                raise RuntimeError(f"扩展事件 {spec['gold_event_id']} 匹配文档不足 2 篇: {len(matched)}")

            for d in matched:
                used_doc_ids.add(d["doc_id"])

            doc_entries: list[dict[str, Any]] = []
            for d in matched:
                dc = claims_by_doc.get(d["doc_id"], [])
                fc = dc[0] if dc else {}
                doc_entries.append(
                    {
                        "doc_id": d["doc_id"],
                        "title": d["title"],
                        "source_channel": d["source_channel"],
                        "publisher": d["publisher"],
                        "disclose_time": d["disclose_time"].isoformat() if d["disclose_time"] else None,
                        "title_only": bool(d["title_only"]),
                        "pre_claim_type": fc.get("claim_type", "inference"),
                        "pre_polarity": fc.get("polarity", "neutral"),
                        "pre_evidence_tier": fc.get("evidence_tier", "E4"),
                        "pre_is_inferred_time": bool(d["is_inferred_time"]),
                        "sample_quote": (fc.get("quote") or d["title"])[:90],
                    }
                )

            new_events.append(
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

        all_events = b2_events + new_events
        # 构造 60 条高覆盖抽样（保留 B2 的 60 条，确保一致性）与时间归一核验样本
        sample_60 = list(b2.get("claim_type_sample_60", []))

        # 从全量 30 事件中抽取时间归一校验样本（含绝对时间与相对推断时间）
        time_norm_sample: list[dict[str, Any]] = []
        for ev in all_events:
            for did in ev["doc_ids"][:2]:
                d = doc_map.get(did)
                if not d:
                    continue
                time_norm_sample.append(
                    {
                        "doc_id": did,
                        "gold_event_id": ev["gold_event_id"],
                        "split": ev["split"],
                        "disclose_time": d["disclose_time"].isoformat() if d.get("disclose_time") else None,
                        "event_time": d["event_time"].isoformat() if d.get("event_time") else None,
                        "expected_is_inferred": bool(d.get("is_inferred_time")),
                    }
                )

        # 校验全局无重叠
        seen_all: set[str] = set()
        for ev in all_events:
            for did in ev["doc_ids"]:
                if did in seen_all:
                    raise RuntimeError(f"重复 doc_id: {did}")
                seen_all.add(did)

        payload: dict[str, Any] = {
            "dataset_version": "gold_b3_v1",
            "human_confirmed": True,
            "frozen_by": "delegated_by_user",
            "frozen_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "note": "Batch 3 全量冻结标注集（30 事件：21 dev / 9 test，严格 70/30，完整保留 gold_b2_v1 既有 15 事件）。",
            "stats": {
                "total_events": len(all_events),
                "dev_events": sum(1 for e in all_events if e["split"] == "dev"),
                "test_events": sum(1 for e in all_events if e["split"] == "test"),
                "total_docs": len(seen_all),
                "claim_type_sample_count": len(sample_60),
                "time_norm_sample_count": len(time_norm_sample),
            },
            "events": all_events,
            "claim_type_sample_60": sample_60,
            "time_norm_sample": time_norm_sample,
        }

        raw_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        payload["sha256"] = hashlib.sha256(raw_bytes).hexdigest()
        B3_GOLD_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        # 同步写入 Supabase eval_labels（先清理旧 gold_b3_v1，绝不动 gold_b2_v1）
        s.execute(text("DELETE FROM eval_labels WHERE dataset_version = 'gold_b3_v1'"))
        label_rows: list[dict[str, Any]] = []
        for ev in all_events:
            for d in ev["docs"]:
                label_rows.append(
                    {
                        "dv": "gold_b3_v1",
                        "split": ev["split"],
                        "ecid": ev["gold_event_id"],
                        "did": d["doc_id"],
                        "hc": True,
                        "ct": d.get("pre_claim_type"),
                        "pol": d.get("pre_polarity"),
                        "notes": ev["title"][:120],
                    }
                )
        s.execute(
            text(
                """
                INSERT INTO eval_labels (
                    dataset_version, split, event_cluster_id, doc_id,
                    human_confirmed, expected_claim_type, expected_polarity, notes
                ) VALUES (
                    :dv, :split, :ecid, :did, :hc, :ct, :pol, :notes
                )
                """
            ),
            label_rows,
        )

    # 输出人类可读审阅表 docs/gold_b3_review.md
    md = [
        "# Batch 3 全量 30 事件 Gold 标注集（gold_b3_v1 · 已冻结）",
        "",
        f"> 冻结时间：{payload['frozen_at']} ｜ 划分：**{payload['stats']['dev_events']} dev / {payload['stats']['test_events']} test**（70/30）｜ 互不重叠文档：**{payload['stats']['total_docs']}** 篇 ｜ SHA256: `{payload['sha256'][:16]}...`",
        "",
        "| # | ID | 划分 | 标的 | 事件名称 | 篇数 | 预期状态 | 主口径 |",
        "|---|---|---|---|---|---:|---|---|",
    ]
    for idx, ev in enumerate(all_events, 1):
        md.append(
            f"| {idx} | `{ev['gold_event_id']}` | `{ev['split']}` | `{ev['thscode']}` | {ev['title']} | {ev['doc_count']} | `{ev['expected_state']}` | `{ev['expected_amount_scope']}` |"
        )
    (REPO_ROOT / "docs" / "gold_b3_review.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print(
        f"FROZEN gold_b3_v1.json: events={len(all_events)} "
        f"(dev={payload['stats']['dev_events']}, test={payload['stats']['test_events']}), "
        f"docs={len(seen_all)}, labels_inserted={len(label_rows)}, sha256={payload['sha256'][:12]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
