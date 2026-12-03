"""JSON Schema 契约测试与故障注入回归测试。"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_ROOT = REPO_ROOT / "services" / "pipeline"
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from llm.client import extract_claims_with_llm  # noqa: E402

SCHEMAS_DIR = REPO_ROOT / "packages" / "schema" / "schemas"


class ContractAndFaultTests(unittest.TestCase):
    def test_claim_and_event_and_error_schemas_validate_examples(self) -> None:
        claim_schema = json.loads((SCHEMAS_DIR / "claim.schema.json").read_text(encoding="utf-8"))
        sample_claim = {
            "claim_id": "clm_doc_0001_01",
            "doc_id": "doc_0001",
            "event_id": "evt_300209_sz_rumor_clarify_01",
            "subject": "行云科技",
            "action_code": "rumor_clarify",
            "object_text": "不存在算力设备被海关扣留情形",
            "quote": "至今未发生任何算力设备及相关商品被海关扣留、滞留等无法通关的情形",
            "span_start": 0,
            "span_end": 34,
            "claim_type": "fact",
            "polarity": "deny",
            "evidence_tier": "E1",
            "confidence": 0.95,
            "amount_decimal": None,
            "amount_raw": None,
            "amount_unit": None,
            "amount_scope": "unknown",
            "claim_time": "2026-08-12T00:00:00Z",
            "is_inferred_time": False,
            "fingerprint": "fp_001",
        }
        jsonschema.validate(instance=sample_claim, schema=claim_schema)

        err_schema = json.loads((SCHEMAS_DIR / "api_error.schema.json").read_text(encoding="utf-8"))
        sample_err = {
            "code": "SOURCE_TIMEOUT",
            "message": "数据未获取：iFinD MCP 请求超时",
            "detail": None,
            "degraded": [{"capability": "ifind_mcp", "reason": "SOURCE_TIMEOUT"}],
            "retryable": True,
        }
        jsonschema.validate(instance=sample_err, schema=err_schema)

    def test_llm_fault_injection_degrades_explicitly(self) -> None:
        res_timeout = extract_claims_with_llm(
            doc_id="doc_test",
            title="测试澄清",
            content_text="公司澄清网传内容不属实。",
            company_name="行云科技",
            publisher="交易所公告",
            disclose_date="2026-08-12",
            session=None,
            fault_profile="LLM_TIMEOUT",
        )
        self.assertTrue(res_timeout.degraded)
        self.assertEqual(res_timeout.error_code, "LLM_TIMEOUT")
        self.assertEqual(res_timeout.claims, [])

        res_bad_json = extract_claims_with_llm(
            doc_id="doc_test",
            title="测试澄清",
            content_text="公司澄清网传内容不属实。",
            company_name="行云科技",
            publisher="交易所公告",
            disclose_date="2026-08-12",
            session=None,
            fault_profile="LLM_INVALID_JSON",
        )
        self.assertTrue(res_bad_json.degraded)
        self.assertEqual(res_bad_json.error_code, "LLM_INVALID_OUTPUT")


if __name__ == "__main__":
    unittest.main()
