"""Batch 4 自动化鲁棒性与合规测试：14 条异常注入矩阵、全站文案与实库结论合规审计、DEMO_MODE 离线校验。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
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

from app.config import load_settings  # noqa: E402
from app.db import get_engine  # noqa: E402
from llm.client import run_structured_prompt  # noqa: E402
from pipeline.s0_ingest import run_s0_ingest  # noqa: E402
from pipeline.s4_merge import build_assertion_groups_for_event, judge_pairs_with_cache  # noqa: E402
from pipeline.s6_versions import compute_version_history_for_event  # noqa: E402
from pipeline.s7_summary import _group_amounts_by_scope  # noqa: E402
from rules.clustering import assign_doc_clusters, compute_event_state  # noqa: E402
from rules.compliance import check_compliance  # noqa: E402
from rules.tier_and_guard import compute_evidence_tier  # noqa: E402
from rules.time_norm import infer_event_time  # noqa: E402


class Batch4FaultAndComplianceTests(unittest.TestCase):
    def test_01_02_source_timeout_empty_partial_never_silent(self) -> None:
        """异常 #1 iFinD 超时 & #2 接口 200 但空（+ SOURCE_PARTIAL），必须显式落日志并报 failed/degraded。"""
        conn = get_engine().connect()
        trans = conn.begin()
        session = Session(bind=conn)
        try:
            r1 = run_s0_ingest(session, run_id="b4_test_timeout", fault_profile="SOURCE_TIMEOUT")
            self.assertEqual(r1["status"], "failed")
            self.assertEqual(r1["degraded"][0]["reason"], "SOURCE_TIMEOUT")

            r2 = run_s0_ingest(session, run_id="b4_test_empty", fault_profile="SOURCE_EMPTY_DEGRADED")
            self.assertEqual(r2["status"], "degraded")
            self.assertEqual(r2["degraded"][0]["reason"], "SOURCE_EMPTY")

            r3 = run_s0_ingest(session, run_id="b4_test_partial", fault_profile="SOURCE_PARTIAL")
            self.assertEqual(r3["status"], "degraded")
            self.assertEqual(r3["degraded"][0]["reason"], "SOURCE_PARTIAL")

            logs = session.execute(
                text(
                    """
                    SELECT run_id, fetch_status, http_status, error_code
                    FROM fetch_status_log
                    WHERE run_id IN ('b4_test_timeout', 'b4_test_empty', 'b4_test_partial')
                    ORDER BY log_id ASC
                    """
                )
            ).mappings().all()
            self.assertEqual(len(logs), 3)
            self.assertEqual(logs[0]["fetch_status"], "failed")
            self.assertEqual(logs[1]["http_status"], 200)
            self.assertEqual(logs[1]["fetch_status"], "partial")
            self.assertEqual(logs[2]["error_code"], "SOURCE_PARTIAL")
        finally:
            session.close()
            trans.rollback()
            conn.close()

    def test_03_to_14_deterministic_invariants_and_fault_matrix(self) -> None:
        """覆盖异常 #3 #5 #6 #8 #9 #10 #11 #13 #14（其余 #4 #7 #12 在下方实库测试断言）。"""
        # #3 仅标题无正文降一档
        self.assertEqual(
            compute_evidence_tier(
                source_channel="kuaicha_notice_meta",
                publisher="深交所",
                title="关于对外投资公告",
                content_text="",
                title_only=True,
                language="zh",
                has_quant=False,
            ),
            "E3",
        )

        # #5 标题与正文矛盾存在 open 冲突 -> state=disputed
        self.assertEqual(
            compute_event_state([{"evidence_tier": "E1", "polarity": "affirm", "has_quant": True}], open_conflict_count=1),
            "disputed",
        )

        # #6 传闻与否认字面相似，不合并且触发 pending -> denied 版本翻转
        pair_claims = [
            {
                "claim_id": "c_r",
                "doc_id": "d_r",
                "action_code": "rumor_clarify",
                "amount_scope": "unknown",
                "polarity": "affirm",
                "claim_type": "rumor",
                "evidence_tier": "E5",
                "cluster_id": "clu_r",
                "disclose_time": datetime(2026, 8, 11, tzinfo=UTC),
                "quote": "网传公司核心产线停工",
                "doc_title": "传闻",
                "amount_decimal": None,
            },
            {
                "claim_id": "c_d",
                "doc_id": "d_d",
                "action_code": "rumor_clarify",
                "amount_scope": "unknown",
                "polarity": "deny",
                "claim_type": "fact",
                "evidence_tier": "E1",
                "cluster_id": "clu_d",
                "disclose_time": datetime(2026, 8, 12, tzinfo=UTC),
                "quote": "公司澄清产线停工传闻不属实",
                "doc_title": "澄清公告",
                "amount_decimal": None,
            },
        ]
        ags = build_assertion_groups_for_event("evt_m6", pair_claims)
        self.assertEqual(len(ags), 2)
        vers = compute_version_history_for_event(
            event_id="evt_m6", entity_name="测试标的", claims=pair_claims, open_conflict_count=0
        )
        self.assertEqual([v["state_after"] for v in vers], ["pending", "denied"])

        # #8 模糊时间“近期” -> is_inferred_time=True
        _, inf_flag = infer_event_time("公司近期与客户达成算力供货合作。", datetime(2026, 9, 10, tzinfo=UTC))
        self.assertTrue(inf_flag)

        # #9 LLM 非法 JSON / 超时 / 缓存绕过均显式 degraded
        r_invalid = run_structured_prompt(
            prompt_file="merge_judge_v1.json",
            user_payload="test",
            fault_profile="LLM_INVALID_JSON",
        )
        self.assertTrue(r_invalid.degraded)
        self.assertEqual(r_invalid.error_code, "LLM_INVALID_OUTPUT")

        r_timeout = run_structured_prompt(
            prompt_file="merge_judge_v1.json",
            user_payload="test",
            fault_profile="LLM_TIMEOUT",
        )
        self.assertTrue(r_timeout.degraded)
        self.assertEqual(r_timeout.error_code, "LLM_TIMEOUT")

        # 验证 merge_judge 注入超时会降级且标志 llm_degraded=True
        decs, _, audits, llm_deg = judge_pairs_with_cache(
            docs_by_id={
                "d1": {"doc_id": "d1", "title": "合同公告", "content_text": "签署合同", "source_channel": "ifind_notice"},
                "d2": {"doc_id": "d2", "title": "合同跟进", "content_text": "签署合同补充协议", "source_channel": "ifind_news"},
            },
            candidate_pairs=[{"left_doc_id": "d1", "right_doc_id": "d2", "score": 0.45}],
            cached_outputs={},
            fault_profile="LLM_TIMEOUT",
            use_llm=True,
        )
        self.assertTrue(llm_deg)
        self.assertEqual(decs[("d1", "d2")]["actor"], "rule")
        self.assertEqual(audits[0]["action"], "merge_judge_failed")

        # #10 10 家转载 E5 仍为 E5 不升权 + #14 媒体改写同簇
        reprint_docs = [
            {
                "doc_id": f"rep_{i}",
                "ticker": "002281.SZ",
                "title": "网传公司产线停工小作文",
                "content_text": "市场传闻公司近期面临物料短缺。",
                "disclose_dt": datetime(2026, 8, 11, tzinfo=UTC),
            }
            for i in range(10)
        ]
        clus = assign_doc_clusters(reprint_docs)
        self.assertEqual(len(clus), 1)
        ag_rep = build_assertion_groups_for_event(
            "evt_rep10",
            [
                {
                    "claim_id": f"cr_{i}",
                    "doc_id": f"rep_{i}",
                    "action_code": "rumor_clarify",
                    "amount_scope": "unknown",
                    "polarity": "affirm",
                    "claim_type": "rumor",
                    "evidence_tier": "E5",
                    "cluster_id": clus[0]["cluster_id"],
                    "quote": "市场传闻公司近期面临物料短缺",
                }
                for i in range(10)
            ],
        )
        self.assertEqual(ag_rep[0]["independent_cluster_count"], 1)
        self.assertEqual(ag_rep[0]["best_tier"], "E5")
        self.assertFalse(ag_rep[0]["is_corroborated"])

        # #11 英文材料返回 None
        self.assertIsNone(
            compute_evidence_tier(
                source_channel="ifind_notice",
                publisher="SEC",
                title="Form 10-Q",
                content_text="Revenue grew 80%",
                title_only=False,
                language="en",
                has_quant=True,
            )
        )

        # #13 金额口径分离不相加
        amt_groups = _group_amounts_by_scope(
            [
                {"claim_id": "a1", "doc_id": "d1", "evidence_tier": "E2", "amount_raw": "100亿元", "amount_decimal": Decimal("10000000000"), "amount_unit": "CNY", "amount_scope": "framework"},
                {"claim_id": "a2", "doc_id": "d2", "evidence_tier": "E1", "amount_raw": "1亿元", "amount_decimal": Decimal("100000000"), "amount_unit": "CNY", "amount_scope": "new"},
            ]
        )
        self.assertEqual(set(amt_groups.keys()), {"framework", "new"})

    def test_04_07_11_live_db_and_full_compliance_audit(self) -> None:
        """按可用样本核验数据边界，扫描前端和事件结论的合规词表。"""
        has_private_fixtures = (REPO_ROOT / "data" / "fixtures" / "raw_docs.jsonl").is_file()
        conn = get_engine().connect()
        session = Session(bind=conn)
        try:
            reprints = session.execute(text("SELECT COUNT(*) FROM raw_docs WHERE is_reprint = TRUE")).scalar()
            if has_private_fixtures:
                self.assertGreaterEqual(int(reprints or 0), 1)

            en_claims = session.execute(
                text("SELECT COUNT(*) FROM claims c JOIN raw_docs d ON d.doc_id = c.doc_id WHERE d.language = 'en'")
            ).scalar()
            self.assertEqual(int(en_claims or 0), 0)

            mentions = session.execute(
                text("SELECT raw_mention, candidate_entity_ids, resolved_entity_id, status FROM entity_mentions WHERE raw_mention = '曙光'")
            ).mappings().all()
            if has_private_fixtures:
                self.assertGreaterEqual(len(mentions), 1)
            if mentions and mentions[0]["status"] == "unresolved":
                self.assertIsNone(mentions[0]["resolved_entity_id"])
                self.assertGreaterEqual(len(mentions[0]["candidate_entity_ids"]), 2)

            # 全库 events.one_liner 合规词表扫描
            one_liners = session.execute(text("SELECT event_id, one_liner FROM events")).mappings().all()
            self.assertGreater(len(one_liners), 100 if has_private_fixtures else 0)
            for row in one_liners:
                ok, bad = check_compliance(row["one_liner"])
                self.assertTrue(ok, f"事件 {row['event_id']} one_liner 触发投顾违规词: {bad}")
        finally:
            session.close()
            conn.close()

        # 全站前端 TSX 文案合规词表审计（允许合规免责声明，绝不允许实际投顾话术）
        web_dir = REPO_ROOT / "apps" / "web"
        tsx_files = list((web_dir / "app").rglob("*.tsx")) + list((web_dir / "components").rglob("*.tsx"))
        self.assertGreater(len(tsx_files), 10)
        for p in tsx_files:
            content = p.read_text(encoding="utf-8")
            ok, bad = check_compliance(content)
            self.assertTrue(ok, f"前端文件 {p.name} 包含禁止投顾词表: {bad}")

        # 核验页脚免责声明与行情历史声明文案存在
        layout_txt = (web_dir / "app" / "layout.tsx").read_text(encoding="utf-8")
        self.assertIn("不构成任何投资建议", layout_txt)
        market_txt = (web_dir / "components" / "MarketWindowCard.tsx").read_text(encoding="utf-8")
        self.assertIn("历史", market_txt)

    def test_demo_mode_offline_settings_and_no_network_miss(self) -> None:
        """验证 DEMO_MODE=true 时无需外部 API Key 可加载配置，且未命中缓存时明确降级而不发外网。"""
        s = load_settings(
            env_file=REPO_ROOT / ".env.nonexistent",
            environ={"DEMO_MODE": "true", "DATABASE_URL": "postgresql://postgres:postgres@localhost:5432/event_ledger"},
        )
        self.assertEqual(s.llm_api_key, "demo-offline-mode")
        self.assertEqual(s.ifind_mcp_key, "demo-offline-mode")

        old_env = json.dumps({"k": True})  # dummy no-op
        _ = old_env
        import os
        prev_key = os.environ.get("LLM_API_KEY")
        prev_demo = os.environ.get("DEMO_MODE")
        try:
            os.environ["DEMO_MODE"] = "true"
            os.environ["LLM_API_KEY"] = "demo-offline-mode"
            res = run_structured_prompt(
                prompt_file="merge_judge_v1.json",
                user_payload="offline-test-miss",
                cached_outputs={},
            )
            self.assertTrue(res.degraded)
            self.assertEqual(res.error_code, "LLM_OFFLINE_CACHE_MISS")
        finally:
            if prev_key is None:
                os.environ.pop("LLM_API_KEY", None)
            else:
                os.environ["LLM_API_KEY"] = prev_key
            if prev_demo is None:
                os.environ.pop("DEMO_MODE", None)
            else:
                os.environ["DEMO_MODE"] = prev_demo


    def test_v11_live_ai_analyze_and_event_qa_degrade_safely(self) -> None:
        from pipeline.realtime_ai import analyze_live_intel, ask_event_assistant, load_curated_config

        prompt_path = (
            Path(__file__).resolve().parents[1] / "prompts" / "event_qa_v1.json"
        )
        prompt_obj = json.loads(prompt_path.read_text(encoding="utf-8"))
        self.assertEqual(prompt_obj["id"], "event_qa")
        props = prompt_obj["schema"]["properties"]
        self.assertIn("answer", props)
        self.assertIn("evidence_points", props)
        self.assertIn("uncertainties", props)

        conn = get_engine().connect()
        trans = conn.begin()
        session = Session(bind=conn)
        try:
            res_amb = analyze_live_intel(
                session,
                title="曙光宣布新一代液冷服务器集群完成适配",
                content_text="曙光今日披露其液冷方案通过智算中心测试，未披露上市代码。",
                source_channel="news",
                publisher="测试快讯",
                commit=False,
                use_llm=False,
            )
            self.assertTrue(res_amb["ok"])
            self.assertIsNotNone(res_amb["ambiguous_mention"])
            self.assertGreaterEqual(len(res_amb["claims"]), 1)
            c0 = res_amb["claims"][0]
            src = c0["source_text_for_span"]
            self.assertGreater(c0["span_end"], c0["span_start"])
            self.assertEqual(
                src[c0["span_start"] : c0["span_end"]],
                c0["quote"],
            )

            res_qa = ask_event_assistant(
                session,
                event_id=load_curated_config()["curated_event_ids"][0],
                question="请总结该事件目前的核心分歧点？",
                fault_profile="LLM_TIMEOUT",
                use_llm=True,
            )
            self.assertTrue(res_qa["ok"])
            self.assertTrue(res_qa["degraded"])
            self.assertTrue(res_qa["evidence_points"])
            ok_comp, hit = check_compliance(res_qa["answer"])
            self.assertTrue(ok_comp, f"合规命中敏感词: {hit}")
        finally:
            trans.rollback()
            session.close()
            conn.close()


    def test_v20_agent_chat_and_archive_integrity(self) -> None:
        from pipeline.realtime_ai import load_curated_config, run_agent_chat

        data_dir = REPO_ROOT / "data"
        curated = load_curated_config()
        if (data_dir / "curated_events.json").is_file():
            self.assertEqual(len(curated["curated_event_ids"]), 20)
            manifest_path = data_dir / "benchmark_archive" / "MANIFEST.md"
            self.assertIn("401", manifest_path.read_text(encoding="utf-8"))
        else:
            self.assertEqual(
                curated["curated_event_ids"],
                [
                    "evt_demo001_rumor_clarify_01",
                    "evt_demo002_earnings_01",
                    "evt_demo003_contract_framework_01",
                    "evt_demo004_rumor_clarify_01",
                    "evt_demo005_product_tech_01",
                    "evt_demo006_rumor_clarify_01",
                    "evt_demo007_product_tech_01",
                    "evt_demo008_earnings_01",
                ],
            )

        prompt_path = (
            Path(__file__).resolve().parents[1] / "prompts" / "agent_chat_v1.json"
        )
        prompt_obj = json.loads(prompt_path.read_text(encoding="utf-8"))
        self.assertEqual(prompt_obj["id"], "agent_chat")
        props = prompt_obj["schema"]["properties"]
        self.assertIn("citations", props)
        self.assertIn("key_points", props)

        conn = get_engine().connect()
        trans = conn.begin()
        session = Session(bind=conn)
        try:
            res_brief = run_agent_chat(
                session,
                message="生成今日投研异动简报",
                project_id="all",
                workflow_id="daily_briefing",
                fault_profile="LLM_TIMEOUT",
                use_llm=True,
            )
            self.assertTrue(res_brief["ok"])
            self.assertEqual(res_brief["kind"], "briefing")
            self.assertTrue(res_brief["degraded"])
            self.assertTrue(res_brief["span_cards"])
            ok_comp, hit = check_compliance(res_brief["answer"])
            self.assertTrue(ok_comp, f"合规命中敏感词: {hit}")

            res_amb = run_agent_chat(
                session,
                message="测试曙光多实体歧义拦截",
                project_id="all",
                workflow_id="ambiguity_guard",
                use_llm=False,
            )
            self.assertTrue(res_amb["ok"])
            self.assertEqual(res_amb["kind"], "ambiguity_guard")
            self.assertIsNotNone(res_amb["analyze_result"]["ambiguous_mention"])
        finally:
            trans.rollback()
            session.close()
            conn.close()


    def test_v21_intent_router_and_sse_stream(self) -> None:
        from pipeline.realtime_ai import classify_agent_intent, stream_agent_chat

        conn = get_engine().connect()
        session = Session(bind=conn)
        try:
            self.assertEqual(
                classify_agent_intent(session, message="你好，请解释一下什么是 1.6T 光模块？"),
                "chat",
            )
            self.assertEqual(
                classify_agent_intent(session, message="复盘光迅科技传闻与官方澄清的证据链"),
                "event_qa",
            )
            self.assertEqual(
                classify_agent_intent(session, message="生成今日投研异动简报"),
                "daily_briefing",
            )
            self.assertEqual(
                classify_agent_intent(session, message="测试曙光多实体歧义拦截"),
                "ambiguity_guard",
            )
            self.assertEqual(
                classify_agent_intent(
                    session,
                    message="公司今日发布重要公告称，报告期内高速连接器产品实现营业收入18.40亿元，占总收入26.5%，并完成核心客户认证进入批量交付阶段，相关财务数据经审计机构复核确认。",
                ),
                "live_analyze",
            )
        finally:
            session.close()
            conn.close()

        # 验证 chat 分支 SSE 降级流式输出与合规
        chat_frames = list(
            stream_agent_chat(
                message="你好，介绍一下你自己",
                mode="auto",
                fault_profile="LLM_TIMEOUT",
                use_llm=True,
            )
        )
        chat_raw = "".join(chat_frames)
        self.assertIn("event: route", chat_raw)
        self.assertIn('"route": "chat"', chat_raw)
        self.assertIn("event: delta", chat_raw)
        self.assertIn("event: result", chat_raw)
        self.assertIn("event: done", chat_raw)

        # 验证 event_agent 分支 SSE 步骤实时推进与合规
        agent_frames = list(
            stream_agent_chat(
                message="复盘光迅科技传闻澄清",
                mode="auto",
                fault_profile="LLM_TIMEOUT",
                use_llm=True,
            )
        )
        agent_raw = "".join(agent_frames)
        self.assertIn('"route": "event_agent"', agent_raw)
        self.assertIn("event: step", agent_raw)
        self.assertIn('"status": "in_progress"', agent_raw)
        self.assertIn('"status": "done"', agent_raw)
        self.assertIn("event: delta", agent_raw)
        self.assertIn("event: result", agent_raw)
        self.assertIn("event: done", agent_raw)
        ok_comp, hit = check_compliance(agent_raw)
        self.assertTrue(ok_comp, f"SSE 流命中违规词: {hit}")


    def test_v23_live_sources_and_force_new_event_import(self) -> None:
        from pipeline.live_sources import (
            fetch_live_fuyao_market,
            resolve_query_target,
            search_live_ifind_intel,
        )
        from pipeline.realtime_ai import analyze_live_intel, classify_agent_intent

        conn = get_engine().connect()
        trans = conn.begin()
        session = Session(bind=conn)
        try:
            # 1. 验证意图分流与库外公司识别
            self.assertEqual(
                classify_agent_intent(session, message="任意问题", mode="live"),
                "live_search",
            )
            self.assertEqual(
                classify_agent_intent(session, message="帮我查一下贵州茅台 600519 最新公告和行情"),
                "live_search",
            )
            self.assertEqual(
                classify_agent_intent(session, message="你好，请用通俗语言介绍什么是量化交易？"),
                "chat",
            )
            self.assertEqual(
                classify_agent_intent(session, message="光迅科技官方澄清公告与传闻有哪些冲突？"),
                "event_qa",
            )

            t_info = resolve_query_target("看看宁德时代最近的公告")
            self.assertEqual(t_info["thscode"], "300750.SZ")
            self.assertEqual(t_info["company_name"], "宁德时代")

            # 2. 验证外部源注入故障显式降级不崩溃
            res_ifind_fail = search_live_ifind_intel(
                "贵州茅台",
                thscode="600519.SH",
                fault_profile="SOURCE_TIMEOUT",
            )
            self.assertFalse(res_ifind_fail["ok"])
            self.assertTrue(res_ifind_fail["degraded"])
            self.assertEqual(res_ifind_fail["degraded_reason"], "SOURCE_TIMEOUT")

            res_mkt_fail = fetch_live_fuyao_market(
                "600519.SH",
                company_name="贵州茅台",
                fault_profile="SOURCE_EMPTY_DEGRADED",
            )
            self.assertEqual(res_mkt_fail["status"], "degraded")

            # 3. 验证库外公司 force_new_event=True 事务内建档（不污染生产库）
            imp_res = analyze_live_intel(
                session,
                title="贵州茅台关于控股股东增持及年度经营数据公告",
                content_text="公司发布公告显示，报告期实现营业总收入1505.60亿元，生产经营稳定运行。",
                thscode="600519.SH",
                company_name="测试标的新建_茅台",
                source_channel="ifind_notice",
                publisher="上交所披露",
                commit=True,
                force_new_event=True,
                url="https://www.sse.com.cn/mock/600519",
                disclose_time="2026-12-01T08:00:00Z",
                use_llm=False,
            )
            self.assertTrue(imp_res["ok"])
            self.assertIsNotNone(imp_res["committed_event_id"])
            self.assertTrue(str(imp_res["committed_event_id"]).startswith("evt_live_"))
            self.assertGreaterEqual(len(imp_res["claims"]), 1)
        finally:
            trans.rollback()
            session.close()
            conn.close()


if __name__ == "__main__":
    unittest.main()
