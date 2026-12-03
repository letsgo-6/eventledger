"""Batch 2 硬化单元测试：极性不合并、转载不升权、金额口径分离、数字防幻觉与合规拦截。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
import sys
import unittest

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from pipeline.s4_merge import build_assertion_groups_for_event  # noqa: E402
from pipeline.s6_versions import compute_version_history_for_event  # noqa: E402
from pipeline.s7_summary import _group_amounts_by_scope  # noqa: E402
from pipeline.s8_notices import compute_merge_bucket_key  # noqa: E402
from rules.compliance import check_compliance, verify_summary_numbers  # noqa: E402


class Batch2HardeningTests(unittest.TestCase):
    def test_opposite_polarity_never_merges_and_triggers_version_flip(self) -> None:
        # 传闻与否认句字面高度相似，极性相反绝不能合并到同一 assertion_group
        claims = [
            {
                "claim_id": "c1",
                "doc_id": "d1",
                "action_code": "rumor_clarify",
                "amount_scope": "unknown",
                "polarity": "affirm",
                "claim_type": "rumor",
                "evidence_tier": "E5",
                "cluster_id": "clu_1",
                "disclose_time": datetime(2026, 8, 11, tzinfo=UTC),
                "quote": "网传行云科技算力卡被海关扣留。",
                "doc_title": "传闻",
                "amount_decimal": None,
            },
            {
                "claim_id": "c2",
                "doc_id": "d2",
                "action_code": "rumor_clarify",
                "amount_scope": "unknown",
                "polarity": "deny",
                "claim_type": "fact",
                "evidence_tier": "E1",
                "cluster_id": "clu_2",
                "disclose_time": datetime(2026, 8, 12, tzinfo=UTC),
                "quote": "行云科技澄清：未发生任何算力卡被海关扣留情形。",
                "doc_title": "澄清公告",
                "amount_decimal": None,
            },
        ]
        ags = build_assertion_groups_for_event("evt_test", claims)
        self.assertEqual(len(ags), 2)
        self.assertNotEqual(claims[0]["assertion_group_id"], claims[1]["assertion_group_id"])

        versions = compute_version_history_for_event(
            event_id="evt_test",
            entity_name="行云科技",
            claims=claims,
            open_conflict_count=0,
        )
        self.assertEqual(len(versions), 2)
        self.assertEqual(versions[0]["state_after"], "pending")
        self.assertEqual(versions[1]["state_after"], "denied")
        self.assertIn("c1", versions[1]["diff_json"]["overturned"])

    def test_ten_e5_reprints_stay_e5_and_single_cluster(self) -> None:
        claims = [
            {
                "claim_id": f"c_{i}",
                "doc_id": f"d_{i}",
                "action_code": "rumor_clarify",
                "amount_scope": "unknown",
                "polarity": "affirm",
                "claim_type": "rumor",
                "evidence_tier": "E5",
                "cluster_id": "clu_same_reprint",
                "quote": "网传大额订单消息。",
            }
            for i in range(10)
        ]
        ags = build_assertion_groups_for_event("evt_reprint", claims)
        self.assertEqual(len(ags), 1)
        self.assertEqual(ags[0]["best_tier"], "E5")
        self.assertEqual(ags[0]["independent_cluster_count"], 1)
        self.assertFalse(ags[0]["is_corroborated"])

    def test_amount_scopes_never_summed_and_grouped_separately(self) -> None:
        claims = [
            {
                "claim_id": "c_fw",
                "doc_id": "d_fw",
                "evidence_tier": "E2",
                "amount_raw": "100亿元",
                "amount_decimal": Decimal("10000000000"),
                "amount_unit": "CNY",
                "amount_scope": "framework",
            },
            {
                "claim_id": "c_new",
                "doc_id": "d_new",
                "evidence_tier": "E1",
                "amount_raw": "1亿元",
                "amount_decimal": Decimal("100000000"),
                "amount_unit": "CNY",
                "amount_scope": "new",
            },
        ]
        grouped = _group_amounts_by_scope(claims)
        self.assertIn("framework", grouped)
        self.assertIn("new", grouped)
        self.assertEqual(len(grouped["framework"]), 1)
        self.assertEqual(len(grouped["new"]), 1)

    def test_number_guard_and_compliance_guard(self) -> None:
        quotes = ["公司在手算力长期订单约150.82亿元，未发生扣留情形。"]
        ok, bad = verify_summary_numbers("公司澄清未发生扣留，在手订单约150.82亿元。", quotes)
        self.assertTrue(ok, bad)

        ok_hallu, bad_hallu = verify_summary_numbers("公司明年营收将达999亿元。", quotes)
        self.assertFalse(ok_hallu)
        self.assertIn("999亿元", bad_hallu)

        # 合规词表拦截建议，但不误杀客观事实
        c_ok_fact, _ = check_compliance("公司披露股东减持计划已完成，同步推进回购增持。")
        self.assertTrue(c_ok_fact)

        c_bad_adv, terms = check_compliance("该标的业绩超预期，预计上涨30%，建议买入，目标价80元。")
        self.assertFalse(c_bad_adv)
        self.assertIn("建议买入", terms)
        self.assertIn("目标价", terms)

    def test_notice_24h_merge_bucket_key(self) -> None:
        t1 = datetime(2026, 8, 12, 2, 0, tzinfo=UTC)  # 上海 10:00
        t2 = datetime(2026, 8, 12, 14, 0, tzinfo=UTC) # 上海 22:00
        self.assertEqual(
            compute_merge_bucket_key("evt_1", t1),
            compute_merge_bucket_key("evt_1", t2),
        )


if __name__ == "__main__":
    unittest.main()
