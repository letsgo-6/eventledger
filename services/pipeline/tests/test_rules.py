"""确定性规则内核单元测试（Span、时间、金额、等级、簇聚与状态机）。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
import sys
from pathlib import Path
import unittest

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from rules.amount_norm import parse_amount  # noqa: E402
from rules.clustering import assign_doc_clusters, compute_event_state  # noqa: E402
from rules.span import locate_quote_span, verify_span  # noqa: E402
from rules.tier_and_guard import (  # noqa: E402
    classify_polarity,
    compute_evidence_tier,
    guard_claim_type,
)
from rules.time_norm import infer_event_time, parse_disclose_time  # noqa: E402


class RulesUnitTests(unittest.TestCase):
    def test_span_unicode_codepoint_accuracy(self) -> None:
        text = "截至本公告披露日，公司在手算力长期3-5年订单规模约150.82亿元，不存在被扣留情形。"
        quote = "公司在手算力长期3-5年订单规模约150.82亿元"
        located = locate_quote_span(text, quote)
        self.assertIsNotNone(located)
        start, end, exact = located  # type: ignore[misc]
        self.assertEqual(exact, quote)
        self.assertTrue(verify_span(text, exact, start, end))
        self.assertFalse(verify_span(text, "公司在手算力订单500亿元", 0, 12))
        self.assertIsNone(locate_quote_span(text, "不存在的一句话"))

    def test_relative_time_marks_inferred_true(self) -> None:
        disclose = parse_disclose_time("2026-08-12T00:00:00Z")
        evt_dt, inferred = infer_event_time("公司近期关注到市场出现不实传闻。", disclose)
        self.assertIsNotNone(evt_dt)
        self.assertTrue(inferred)

        abs_dt, abs_inf = infer_event_time("公司于2026年8月11日发布澄清。", disclose)
        self.assertEqual(abs_dt, datetime(2026, 8, 11, tzinfo=UTC))
        self.assertFalse(abs_inf)

    def test_amount_scope_and_range_no_midpoint(self) -> None:
        long_order = parse_amount("截至本公告日，公司在手算力长期订单约150.82亿元。")
        self.assertIsNotNone(long_order)
        assert long_order is not None
        self.assertEqual(long_order.amount_decimal, Decimal("15082000000.0000"))
        self.assertEqual(long_order.amount_scope, "cumulative")

        framework = parse_amount("双方签署战略合作框架协议，总投资约100亿元。")
        assert framework is not None
        self.assertEqual(framework.amount_scope, "framework")

        rng = parse_amount("预计净利润118,897.57~131,043.02万元。")
        assert rng is not None
        self.assertIsNone(rng.amount_decimal)

    def test_tier_title_only_downgrade_and_english_unprocessed(self) -> None:
        # E1 有量化公告
        t1 = compute_evidence_tier(
            source_channel="ifind_notice",
            publisher="交易所公告",
            title="澄清公告",
            content_text="订单规模约150.82亿元",
            title_only=False,
            language="zh",
            has_quant=True,
        )
        self.assertEqual(t1, "E1")

        # 仅标题自动降档
        t_meta = compute_evidence_tier(
            source_channel="kuaicha_notice_meta",
            publisher="上交所",
            title="关于签署重大合同的公告",
            content_text="",
            title_only=True,
            language="zh",
            has_quant=False,
        )
        self.assertEqual(t_meta, "E3")

        # 英文材料返回 None（不计等级）
        t_en = compute_evidence_tier(
            source_channel="ifind_notice",
            publisher="SEC",
            title="NVDA Form 10-Q",
            content_text="Revenue by Reportable Segments",
            title_only=False,
            language="en",
            has_quant=True,
        )
        self.assertIsNone(t_en)

    def test_e5_cannot_be_fact_and_reprints_share_cluster(self) -> None:
        guarded = guard_claim_type("fact", "E5", "网传某公司订单50亿元", has_quant=True)
        self.assertEqual(guarded, "rumor")

        docs = [
            {"doc_id": "d1", "ticker": "300476.SZ", "title": "胜宏科技澄清：网络流传相关言论不属实", "content_text": "胜宏科技澄清公司生产出货一切正常，网络传闻不实", "disclose_dt": datetime(2026, 7, 13, tzinfo=UTC)},
            {"doc_id": "d2", "ticker": "300476.SZ", "title": "胜宏科技否认负面传闻 称订单持续增加", "content_text": "胜宏科技澄清公司生产出货一切正常，网络传闻不实", "disclose_dt": datetime(2026, 7, 13, tzinfo=UTC)},
        ]
        clusters = assign_doc_clusters(docs)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(docs[0]["cluster_id"], docs[1]["cluster_id"])

    def test_polarity_and_state_machine_flip(self) -> None:
        self.assertEqual(classify_polarity("公司澄清上述网传算力卡被扣留传闻不属实"), "deny")
        self.assertEqual(classify_polarity("关于前期会计差错更正及追溯调整的公告"), "correct")
        self.assertEqual(
            compute_event_state([{"evidence_tier": "E5", "polarity": "affirm"}]),
            "pending",
        )
        self.assertEqual(
            compute_event_state([
                {"evidence_tier": "E5", "polarity": "affirm"},
                {"evidence_tier": "E1", "polarity": "deny"},
            ]),
            "denied",
        )


if __name__ == "__main__":
    unittest.main()
