"""EventLedger 幂等管线编排器与 CLI 入口（Batch 2：S0–S8 全链路）。"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import os
import time
from typing import Any
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_session
from pipeline.s0_ingest import run_s0_ingest
from pipeline.s1_normalize import run_s1_normalize
from pipeline.s2_extract import run_s2_extract
from pipeline.s4_merge import run_s4_merge_and_groups
from pipeline.s5_conflicts import run_s5_conflicts
from pipeline.s6_versions import run_s6_versions
from pipeline.s7_summary import run_s7_summary_and_read_model
from pipeline.s8_notices import run_s8_notices


def _record_stage(
    session: Session,
    *,
    run_id: str,
    stage: str,
    status: str,
    input_count: int,
    output_count: int,
    duration_ms: int,
    error_detail: dict[str, Any] | None = None,
) -> None:
    session.execute(
        text(
            """
            INSERT INTO stage_runs (run_id, stage, status, input_count, output_count, duration_ms, error_detail)
            VALUES (:rid, :st, :status, :ic, :oc, :dur, CAST(:err AS jsonb))
            """
        ),
        {
            "rid": run_id,
            "st": stage,
            "status": status,
            "ic": input_count,
            "oc": output_count,
            "dur": duration_ms,
            "err": json.dumps(error_detail, ensure_ascii=False) if error_detail else None,
        },
    )


def execute_pipeline(
    *,
    scope: str = "all",
    fault_profile: str | None = None,
    use_llm: bool = True,
    stable_demo_notices: bool = False,
) -> dict[str, Any]:
    """执行指定 scope 的管线（sync / build / summarize / notify / all）。"""
    run_id = f"run_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    active_fault = (fault_profile or os.environ.get("FAULT_PROFILE") or "").strip().upper() or None
    degraded_items: list[dict[str, str]] = []

    with get_session() as session:
        session.execute(
            text(
                """
                INSERT INTO pipeline_runs (run_id, scope, status, degraded_items)
                VALUES (:rid, :scope, 'running', '[]'::jsonb)
                """
            ),
            {"rid": run_id, "scope": scope},
        )

    summary: dict[str, Any] = {"run_id": run_id, "scope": scope, "stages": {}}
    final_status = "succeeded"
    error_message: str | None = None

    try:
        # S0 采集
        if scope in ("sync", "all"):
            t0 = time.perf_counter()
            with get_session() as session:
                s0_res = run_s0_ingest(session, run_id=run_id, fault_profile=active_fault)
                _record_stage(
                    session,
                    run_id=run_id,
                    stage="S0",
                    status=s0_res["status"],
                    input_count=0,
                    output_count=s0_res["docs_ingested"],
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_detail={"degraded": s0_res["degraded"]} if s0_res["degraded"] else None,
                )
            summary["stages"]["S0"] = s0_res
            degraded_items.extend(s0_res.get("degraded", []))
            if s0_res["status"] == "failed":
                final_status = "failed"
                error_message = "S0 采集失败：" + ", ".join(d["reason"] for d in s0_res["degraded"])
                raise RuntimeError(error_message)

        # S1–S6 归一、抽取、候选对合并、冲突检测与版本状态机
        if scope in ("build", "all"):
            t0 = time.perf_counter()
            with get_session() as session:
                s1_res = run_s1_normalize(session, run_id=run_id)
                _record_stage(
                    session,
                    run_id=run_id,
                    stage="S1",
                    status="ok",
                    input_count=s1_res["docs_normalized"],
                    output_count=s1_res["clusters_created"],
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            summary["stages"]["S1"] = s1_res

            t0 = time.perf_counter()
            with get_session() as session:
                s2_res = run_s2_extract(session, run_id=run_id, fault_profile=active_fault, use_llm=use_llm)
                _record_stage(
                    session,
                    run_id=run_id,
                    stage="S2",
                    status=s2_res["status"],
                    input_count=s1_res["docs_normalized"],
                    output_count=s2_res["claims_inserted"],
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_detail={"llm_degraded_docs": s2_res["llm_degraded_docs"]} if s2_res["llm_degraded_docs"] else None,
                )
            summary["stages"]["S2"] = s2_res
            if s2_res.get("llm_degraded_docs", 0) > 0:
                degraded_items.append({"capability": "claim_extract", "reason": "LLM_DEGRADED_FALLBACK_TO_RULE"})

            t0 = time.perf_counter()
            with get_session() as session:
                s4_res = run_s4_merge_and_groups(session, run_id=run_id, fault_profile=active_fault, use_llm=use_llm)
                _record_stage(
                    session,
                    run_id=run_id,
                    stage="S3_S4",
                    status=s4_res["status"],
                    input_count=s4_res["candidate_pairs_total"],
                    output_count=s4_res["events_formed"],
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_detail={"reasons": s4_res["degraded_reasons"]} if s4_res["degraded_reasons"] else None,
                )
            summary["stages"]["S3_S4"] = s4_res
            for reason_str in s4_res.get("degraded_reasons", []):
                cap, rsn = reason_str.split(":", 1)
                degraded_items.append({"capability": cap, "reason": rsn})

            t0 = time.perf_counter()
            with get_session() as session:
                s5_res = run_s5_conflicts(session, run_id=run_id, fault_profile=active_fault, use_llm=use_llm)
                _record_stage(
                    session,
                    run_id=run_id,
                    stage="S5",
                    status=s5_res["status"],
                    input_count=s5_res["candidates_detected"],
                    output_count=s5_res["conflicts_saved"],
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            summary["stages"]["S5"] = s5_res
            if s5_res.get("llm_degraded"):
                degraded_items.append({"capability": "conflict_confirm", "reason": "LLM_DEGRADED_NEEDS_REVIEW"})

            t0 = time.perf_counter()
            with get_session() as session:
                reasons_txt = [f"{d['capability']}:{d['reason']}" for d in degraded_items]
                s6_res = run_s6_versions(session, run_id=run_id, degraded_reasons=reasons_txt)
                _record_stage(
                    session,
                    run_id=run_id,
                    stage="S6",
                    status="ok",
                    input_count=s6_res["events_updated"],
                    output_count=s6_res["versions_built"],
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            summary["stages"]["S6"] = s6_res

        # S7 结论合成与读模型重建
        if scope in ("build", "summarize", "all"):
            t0 = time.perf_counter()
            with get_session() as session:
                reasons_txt = [f"{d['capability']}:{d['reason']}" for d in degraded_items]
                s7_res = run_s7_summary_and_read_model(
                    session,
                    run_id=run_id,
                    fault_profile=active_fault,
                    use_llm=use_llm,
                    base_degraded_reasons=reasons_txt,
                )
                _record_stage(
                    session,
                    run_id=run_id,
                    stage="S7",
                    status=s7_res["status"],
                    input_count=s7_res["events_summarized"],
                    output_count=s7_res["read_models_rebuilt"],
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            summary["stages"]["S7"] = s7_res
            if s7_res.get("llm_degraded_count", 0) > 0:
                degraded_items.append({"capability": "summary", "reason": "LLM_DEGRADED_FALLBACK_TO_RULE"})
            if s7_res.get("number_check_failures", 0) > 0:
                degraded_items.append({"capability": "number_guard", "reason": "NUMBER_CHECK_FAILED"})

        # S8 通知与 24h 合并
        if scope in ("build", "notify", "all"):
            t0 = time.perf_counter()
            with get_session() as session:
                s8_res = run_s8_notices(session, run_id=run_id, stable_demo=stable_demo_notices)
                _record_stage(
                    session,
                    run_id=run_id,
                    stage="S8",
                    status="ok",
                    input_count=0,
                    output_count=s8_res["notices_created"] + s8_res["notices_merged_24h"],
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            summary["stages"]["S8"] = s8_res

    except Exception as exc:
        if final_status != "failed":
            final_status = "failed"
        error_message = str(exc)

    if degraded_items and final_status == "succeeded":
        final_status = "degraded"

    with get_session() as session:
        session.execute(
            text(
                """
                UPDATE pipeline_runs
                SET status = :st,
                    degraded_items = CAST(:deg AS jsonb),
                    error_message = :err,
                    finished_at = NOW()
                WHERE run_id = :rid
                """
            ),
            {
                "st": final_status,
                "deg": json.dumps(degraded_items, ensure_ascii=False),
                "err": error_message,
                "rid": run_id,
            },
        )

    summary["status"] = final_status
    summary["degraded"] = degraded_items
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="EventLedger 管线执行器 (S0–S8)")
    parser.add_argument("--scope", default="all", choices=["sync", "build", "summarize", "notify", "all"])
    parser.add_argument("--fault", default=None, help="故障注入配置，如 SOURCE_TIMEOUT / LLM_TIMEOUT")
    parser.add_argument("--no-llm", action="store_true", help="跳过 LLM 调用，纯规则模式运行")
    args = parser.parse_args()

    result = execute_pipeline(scope=args.scope, fault_profile=args.fault, use_llm=not args.no_llm)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
