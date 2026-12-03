"""Batch 3 自动化测试：30 事件 Gold 集完整性、重跑保护、实体消歧与边界材料硬规则。"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

from sqlalchemy import text
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_ROOT = REPO_ROOT / "services" / "pipeline"
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from app.db import get_engine  # noqa: E402
from llm.client import load_prompt  # noqa: E402
from pipeline.human_ops import (  # noqa: E402
    VALID_REASON_CODES,
    human_override_claim,
    human_override_event,
    human_split_from_event,
)
from pipeline.s6_versions import run_s6_versions  # noqa: E402
from pipeline.s7_summary import run_s7_summary_and_read_model  # noqa: E402
from rules.clustering import assign_doc_clusters  # noqa: E402
from rules.tier_and_guard import compute_evidence_tier  # noqa: E402


class Batch3Tests(unittest.TestCase):
    def test_gold_b3_30_events_integrity(self) -> None:
        gold_path = REPO_ROOT / "data" / "gold" / "gold_b3_v1.json"
        if not gold_path.is_file():
            self.skipTest("本地真实盲测集未纳入公开版")
        data = json.loads(gold_path.read_text(encoding="utf-8"))
        self.assertEqual(data["dataset_version"], "gold_b3_v1")
        self.assertTrue(data["human_confirmed"])
        events = data["events"]
        self.assertEqual(len(events), 30)
        dev_evts = [e for e in events if e["split"] == "dev"]
        test_evts = [e for e in events if e["split"] == "test"]
        self.assertEqual(len(dev_evts), 21)
        self.assertEqual(len(test_evts), 9)

        seen_docs: set[str] = set()
        for ev in events:
            self.assertGreaterEqual(len(ev["doc_ids"]), 2, f"{ev['gold_event_id']} 文档数不足 2")
            for did in ev["doc_ids"]:
                self.assertNotIn(did, seen_docs, f"dev/test 存在重叠 doc_id: {did}")
                seen_docs.add(did)

    def test_merge_judge_prompt_v11_loaded(self) -> None:
        cfg = load_prompt("merge_judge_v1.json")
        self.assertEqual(cfg["id"], "merge_judge")
        self.assertEqual(cfg["version"], "v1.1")
        self.assertIn("same_event", cfg["schema"]["required"])

    def test_boundary_rules_english_title_only_and_reprint_cluster(self) -> None:
        # 1. 英文未处理返回 None，仅标题降一档
        tier_en = compute_evidence_tier(
            source_channel="ifind_notice",
            publisher="SEC",
            title="NVDA Form 10-Q",
            content_text="Revenue grew 122%.",
            has_quant=True,
            title_only=False,
            language="en",
        )
        self.assertIsNone(tier_en)

        tier_full = compute_evidence_tier(
            source_channel="ifind_notice",
            publisher="深交所",
            title="关于对外投资进展公告",
            content_text="公司已签署金额为1.5亿元的正式协议。",
            has_quant=True,
            title_only=False,
            language="zh",
        )
        tier_title_only = compute_evidence_tier(
            source_channel="ifind_notice",
            publisher="深交所",
            title="关于对外投资进展公告",
            content_text="",
            has_quant=False,
            title_only=True,
            language="zh",
        )
        self.assertEqual(tier_full, "E1")
        self.assertNotEqual(tier_title_only, "E1")
        self.assertIn(tier_title_only, ("E2", "E3"))

        # 2. 10 篇同内容媒体改写/转载聚为一个独立簇
        docs = [
            {
                "doc_id": f"d_rep_{i}",
                "ticker": "300209.SZ",
                "title": "网传行云科技最新算力大单消息",
                "content_text": "市场传闻公司近期签署百亿算力大单，尚待进一步证实。",
                "disclose_dt": None,
            }
            for i in range(10)
        ]
        clusters = assign_doc_clusters(docs)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(len({d["cluster_id"] for d in docs}), 1)

    def test_reason_codes_and_live_db_rerun_protection_rollback(self) -> None:
        """在真实 Postgres 事务内验证人工修正/拆分 + S6/S7 重跑保护，结束后严格回滚不污染库。"""
        self.assertIn("false_merge", VALID_REASON_CODES)
        self.assertIn("wrong_tier", VALID_REASON_CODES)

        conn = get_engine().connect()
        trans = conn.begin()
        session = Session(bind=conn)
        try:
            # 验证简称撞车记录存在且不默认选中
            mentions = session.execute(
                text("SELECT raw_mention, candidate_entity_ids, resolved_entity_id, status FROM entity_mentions")
            ).mappings().all()
            if (REPO_ROOT / "data" / "fixtures" / "raw_docs.jsonl").is_file():
                self.assertGreaterEqual(len(mentions), 1)
            unresolved_shuguang = [m for m in mentions if m["raw_mention"] == "曙光" and m["status"] == "unresolved"]
            if unresolved_shuguang:
                self.assertIsNone(unresolved_shuguang[0]["resolved_entity_id"])
                self.assertGreaterEqual(len(unresolved_shuguang[0]["candidate_entity_ids"]), 2)

            # 找一个 >=2 条 claims 的真实事件，测试人工覆盖 + 拆分 + 重跑 S6/S7 不覆盖人工值
            sample_evt = session.execute(
                text(
                    """
                    SELECT event_id
                    FROM claims
                    WHERE event_id IS NOT NULL
                    GROUP BY event_id
                    HAVING COUNT(*) >= 2
                    ORDER BY event_id ASC
                    LIMIT 1
                    """
                )
            ).scalar()
            self.assertIsNotNone(sample_evt)

            ev_claims = session.execute(
                text("SELECT claim_id FROM claims WHERE event_id = :eid ORDER BY claim_id ASC"),
                {"eid": sample_evt},
            ).scalars().all()
            locked_ol = "【人工锁定测试结论】该结论应由人工优先保留，重跑不得覆盖。"

            human_override_event(
                session,
                event_id=sample_evt,
                one_liner=locked_ol,
                reason_code="other",
                note="自动化重跑保护回归测试",
                actor="pytest-admin",
            )
            human_override_claim(
                session,
                claim_id=ev_claims[0],
                claim_type="fact",
                evidence_tier="E1",
                reason_code="wrong_tier",
                note="测试提升等级并锁定",
                actor="pytest-admin",
            )
            split_res = human_split_from_event(
                session,
                source_event_id=sample_evt,
                claim_ids=[ev_claims[1]],
                mark_unrelated=True,
                reason_code="false_merge",
                note="测试拆出并锁定无关",
                actor="pytest-admin",
            )
            new_eid = split_res["new_event_id"]

            # 在同一事务中重跑 S6 与 S7（use_llm=False 快速确定性重算）
            run_s6_versions(session, run_id="pytest_rerun_protect")
            run_s7_summary_and_read_model(session, run_id="pytest_rerun_protect", use_llm=False)

            after_ol = session.execute(
                text("SELECT one_liner FROM events WHERE event_id = :eid"),
                {"eid": sample_evt},
            ).scalar()
            self.assertEqual(after_ol, locked_ol)

            after_member_evt = session.execute(
                text("SELECT event_id FROM claims WHERE claim_id = :cid"),
                {"cid": ev_claims[1]},
            ).scalar()
            self.assertEqual(after_member_evt, new_eid)

            after_tier = session.execute(
                text("SELECT evidence_tier FROM claims WHERE claim_id = :cid"),
                {"cid": ev_claims[0]},
            ).scalar()
            self.assertEqual(after_tier, "E1")

            skipped_cnt = session.execute(
                text("SELECT COUNT(*) FROM audit_log WHERE action = 'skipped_due_to_human' AND target_id = :eid"),
                {"eid": sample_evt},
            ).scalar()
            self.assertGreaterEqual(int(skipped_cnt or 0), 1)
        finally:
            session.close()
            trans.rollback()
            conn.close()


if __name__ == "__main__":
    unittest.main()
