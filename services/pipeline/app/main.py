"""EventLedger Pipeline FastAPI 服务（唯一写入方，Batch 3）。"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.request import Request as UrlRequest, urlopen

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.config import load_settings, reload_runtime_env
from app.db import check_db_health, get_session, reset_engine
from pipeline import realtime_ai
from pipeline.human_ops import (
    human_merge_into_event,
    human_override_claim,
    human_override_event,
    human_resolve_entity_mention,
    human_split_from_event,
)
from pipeline.live_sources import (
    _build_ifind_client,
    fetch_live_fuyao_market,
    log_live_fetch_status,
    resolve_query_target,
    search_live_ifind_intel,
)
from pipeline.realtime_ai import (
    analyze_live_intel,
    ask_event_assistant,
    astream_agent_chat,
    run_agent_chat,
)
from pipeline.runner import execute_pipeline
from pipeline.s6_versions import run_s6_versions
from pipeline.s7_summary import run_s7_summary_and_read_model

app = FastAPI(title="EventLedger Pipeline API", version="2.1.0")


class RunTriggerRequest(BaseModel):
    scope: str = Field(default="all", pattern="^(sync|build|summarize|notify|all)$")
    fault_profile: str | None = None
    use_llm: bool = True


class WatchRequest(BaseModel):
    target_type: str = Field(pattern="^(event|entity)$")
    target_id: str = Field(min_length=1)


class MergeEventRequest(BaseModel):
    claim_ids: list[str] | None = None
    source_event_id: str | None = None
    reason_code: str = Field(default="missed_merge")
    note: str = ""
    actor: str = "demo-admin"


class SplitEventRequest(BaseModel):
    claim_ids: list[str] = Field(min_length=1)
    mark_unrelated: bool = False
    new_title: str | None = None
    reason_code: str = Field(default="false_merge")
    note: str = ""
    actor: str = "demo-admin"


class EventOverrideRequest(BaseModel):
    one_liner: str | None = None
    state: str | None = None
    evidence_tier: str | None = None
    title: str | None = None
    reason_code: str = Field(default="other")
    note: str = ""
    actor: str = "demo-admin"


class ClaimOverrideRequest(BaseModel):
    claim_type: str | None = None
    evidence_tier: str | None = None
    polarity: str | None = None
    claim_time: str | None = None
    reason_code: str = Field(default="wrong_type")
    note: str = ""
    actor: str = "demo-admin"


class EntityResolveRequest(BaseModel):
    selected_candidate: str | None = None
    resolved_entity_id: str | None = None
    status: str = Field(default="resolved", pattern="^(resolved|ignored)$")
    note: str = ""
    actor: str = "demo-admin"


class LiveIntelAnalyzeRequest(BaseModel):
    title: str = ""
    content_text: str = ""
    thscode: str | None = None
    company_name: str | None = None
    source_channel: str = Field(default="ifind_news", pattern="^(ifind_notice|ifind_news|ifind_qa|kuaicha_notice_meta)$")
    publisher: str = "实时情报输入"
    commit: bool = False
    target_event_id: str | None = None
    force_new_event: bool = False
    url: str = ""
    disclose_time: str | None = None
    use_llm: bool = True


class LiveFetchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=120)
    thscode: str | None = Field(default=None, max_length=32)
    notice_size: int = Field(default=5, ge=1, le=10)
    news_size: int = Field(default=6, ge=1, le=12)


class EventAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=600)
    use_llm: bool = True


class AgentChatRequest(BaseModel):
    message: str = Field(default="", max_length=4000)
    project_id: str = Field(default="all", max_length=64)
    mode: str = Field(default="auto", pattern="^(auto|chat|qa|analyze|live)$")
    workflow_id: str | None = Field(default=None, max_length=64)
    thscode: str | None = Field(default=None, max_length=32)
    history: list[dict[str, str]] = Field(default_factory=list)
    use_llm: bool = True


class SettingsReloadRequest(BaseModel):
    reset_db: bool = False


class SettingsTestRequest(BaseModel):
    target: str = Field(default="all", pattern="^(all|db|llm|ifind|fuyao)$")


def _check_admin_token(authorization: str | None) -> None:
    expected = os.environ.get("PIPELINE_API_TOKEN", "").strip()
    if not expected:
        return
    if not authorization or authorization != f"Bearer {expected}":
        raise HTTPException(
            status_code=401,
            detail={
                "code": "NOT_FOUND",
                "message": "管理鉴权失败，缺少有效 Bearer Token",
                "detail": None,
                "degraded": [],
                "retryable": False,
            },
        )


def _error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    degraded: list[dict[str, str]] | None = None,
    retryable: bool = False,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "detail": None,
            "degraded": degraded or [],
            "retryable": retryable,
        },
    )


def _is_public_demo() -> bool:
    return os.environ.get("EVENTLEDGER_PUBLIC_DEMO", "").strip().lower() == "true"


@app.middleware("http")
async def enforce_public_demo(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if _is_public_demo():
        path = request.url.path
        health = request.method in ("GET", "HEAD") and path == "/v1/health"
        evidence_query = request.method == "POST" and (
            path == "/v1/agent/chat/stream"
            or re.fullmatch(r"/v1/events/[^/]+/ask", path) is not None
        )
        if not (health or evidence_query):
            return _error_response(
                403, "PUBLIC_DEMO_READ_ONLY", "公开演示仅支持浏览和离线证据问答。"
            )
    return await call_next(request)


@app.get("/v1/health")
def get_health() -> dict[str, Any]:
    """返回数据库、最近同步及最新源健康与能力降级状态。"""
    db_status = check_db_health()
    with get_session() as session:
        latest_run = session.execute(
            text(
                """
                SELECT run_id, scope, status, degraded_items, error_message, started_at, finished_at
                FROM pipeline_runs
                ORDER BY started_at DESC
                LIMIT 1
                """
            )
        ).mappings().first()

        recent_fetch_errors = session.execute(
            text(
                """
                SELECT source_name, fetch_status, error_code, error_message, created_at
                FROM fetch_status_log
                WHERE fetch_status != 'ok'
                ORDER BY created_at DESC
                LIMIT 5
                """
            )
        ).mappings().all()

    return {
        "ok": bool(db_status.get("ok")),
        "public_tables": db_status.get("public_tables", 0),
        "latest_run": dict(latest_run) if latest_run else None,
        "recent_fetch_issues": [dict(r) for r in recent_fetch_errors],
    }


@app.post("/v1/runs")
def trigger_run(
    body: RunTriggerRequest,
    authorization: str | None = Header(default=None),
    x_fault_profile: str | None = Header(default=None, alias="X-Fault-Profile"),
) -> dict[str, Any]:
    _check_admin_token(authorization)
    effective_fault = body.fault_profile or x_fault_profile
    return execute_pipeline(scope=body.scope, fault_profile=effective_fault, use_llm=body.use_llm)


@app.get("/v1/runs/{run_id}")
def get_run_status(run_id: str) -> Any:
    with get_session() as session:
        run_row = session.execute(
            text("SELECT * FROM pipeline_runs WHERE run_id = :rid"),
            {"rid": run_id},
        ).mappings().first()
        if not run_row:
            return _error_response(404, "NOT_FOUND", f"未找到运行记录 {run_id}")

        stages = session.execute(
            text("SELECT * FROM stage_runs WHERE run_id = :rid ORDER BY stage_run_id ASC"),
            {"rid": run_id},
        ).mappings().all()

    return {"run": dict(run_row), "stages": [dict(s) for s in stages]}


@app.post("/v1/events/{event_id}/rebuild")
def rebuild_event(
    event_id: str,
    authorization: str | None = Header(default=None),
) -> Any:
    _check_admin_token(authorization)
    with get_session() as session:
        exists = session.execute(
            text("SELECT 1 FROM events WHERE event_id = :eid"),
            {"eid": event_id},
        ).first()
        if not exists:
            return _error_response(404, "NOT_FOUND", f"未找到事件 {event_id}")
        s6_res = run_s6_versions(session, run_id=f"rebuild_{event_id}")
        s7_res = run_s7_summary_and_read_model(session, run_id=f"rebuild_{event_id}", use_llm=True)
    return {"ok": True, "event_id": event_id, "s6": s6_res, "s7": s7_res}


@app.post("/v1/events/{event_id}/merge")
def merge_into_event(
    event_id: str,
    body: MergeEventRequest,
    authorization: str | None = Header(default=None),
) -> Any:
    _check_admin_token(authorization)
    try:
        with get_session() as session:
            return human_merge_into_event(
                session,
                target_event_id=event_id,
                claim_ids=body.claim_ids,
                source_event_id=body.source_event_id,
                reason_code=body.reason_code,
                note=body.note,
                actor=body.actor,
            )
    except ValueError as exc:
        return _error_response(400, "NOT_FOUND", str(exc))


@app.post("/v1/events/{event_id}/split")
def split_from_event(
    event_id: str,
    body: SplitEventRequest,
    authorization: str | None = Header(default=None),
) -> Any:
    _check_admin_token(authorization)
    try:
        with get_session() as session:
            return human_split_from_event(
                session,
                source_event_id=event_id,
                claim_ids=body.claim_ids,
                mark_unrelated=body.mark_unrelated,
                new_title=body.new_title,
                reason_code=body.reason_code,
                note=body.note,
                actor=body.actor,
            )
    except ValueError as exc:
        return _error_response(400, "NOT_FOUND", str(exc))


@app.post("/v1/events/{event_id}/override")
def override_event(
    event_id: str,
    body: EventOverrideRequest,
    authorization: str | None = Header(default=None),
) -> Any:
    _check_admin_token(authorization)
    try:
        with get_session() as session:
            return human_override_event(
                session,
                event_id=event_id,
                one_liner=body.one_liner,
                state=body.state,
                evidence_tier=body.evidence_tier,
                title=body.title,
                reason_code=body.reason_code,
                note=body.note,
                actor=body.actor,
            )
    except ValueError as exc:
        return _error_response(400, "NOT_FOUND", str(exc))


@app.post("/v1/claims/{claim_id}/override")
def override_claim(
    claim_id: str,
    body: ClaimOverrideRequest,
    authorization: str | None = Header(default=None),
) -> Any:
    _check_admin_token(authorization)
    try:
        with get_session() as session:
            return human_override_claim(
                session,
                claim_id=claim_id,
                claim_type=body.claim_type,
                evidence_tier=body.evidence_tier,
                polarity=body.polarity,
                claim_time=body.claim_time,
                reason_code=body.reason_code,
                note=body.note,
                actor=body.actor,
            )
    except ValueError as exc:
        return _error_response(400, "NOT_FOUND", str(exc))


@app.post("/v1/entities/{mention_id}/resolve")
def resolve_entity_mention(
    mention_id: int,
    body: EntityResolveRequest,
    authorization: str | None = Header(default=None),
) -> Any:
    _check_admin_token(authorization)
    try:
        with get_session() as session:
            return human_resolve_entity_mention(
                session,
                mention_id=mention_id,
                selected_candidate=body.selected_candidate,
                resolved_entity_id=body.resolved_entity_id,
                status=body.status,
                note=body.note,
                actor=body.actor,
            )
    except ValueError as exc:
        return _error_response(400, "NOT_FOUND", str(exc))


@app.post("/v1/watches")
def add_watch(
    body: WatchRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_admin_token(authorization)
    with get_session() as session:
        session.execute(
            text(
                """
                INSERT INTO watches (target_type, target_id)
                VALUES (:tt, :tid)
                ON CONFLICT (target_type, target_id) DO NOTHING
                """
            ),
            {"tt": body.target_type, "tid": body.target_id},
        )
    return {"ok": True, "watched": True, "target_type": body.target_type, "target_id": body.target_id}


@app.delete("/v1/watches")
def remove_watch(
    body: WatchRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_admin_token(authorization)
    with get_session() as session:
        session.execute(
            text("DELETE FROM watches WHERE target_type = :tt AND target_id = :tid"),
            {"tt": body.target_type, "tid": body.target_id},
        )
    return {"ok": True, "watched": False, "target_type": body.target_type, "target_id": body.target_id}


@app.post("/v1/notices/{notice_id}/read")
def mark_notice_read(
    notice_id: int,
    authorization: str | None = Header(default=None),
) -> Any:
    _check_admin_token(authorization)
    with get_session() as session:
        res = session.execute(
            text("UPDATE notices SET is_read = TRUE WHERE notice_id = :nid RETURNING notice_id"),
            {"nid": notice_id},
        ).first()
        if not res:
            return _error_response(404, "NOT_FOUND", f"未找到通知 {notice_id}")
    return {"ok": True, "notice_id": notice_id, "is_read": True}


@app.post("/v1/notices/read-all")
def mark_all_notices_read(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_admin_token(authorization)
    with get_session() as session:
        res = session.execute(text("UPDATE notices SET is_read = TRUE WHERE is_read = FALSE"))
    return {"ok": True, "updated": int(res.rowcount or 0)}


@app.get("/v1/eval/latest")
def get_latest_eval() -> dict[str, Any]:
    with get_session() as session:
        runs = session.execute(
            text("SELECT * FROM eval_runs ORDER BY created_at DESC LIMIT 12")
        ).mappings().all()
        run_ids = [r["eval_run_id"] for r in runs]
        results = (
            session.execute(
                text(
                    """
                    SELECT result_id, eval_run_id, sample_id, is_correct, failure_category, detail_json
                    FROM eval_results
                    WHERE eval_run_id = ANY(:rids)
                    ORDER BY result_id ASC
                    """
                ),
                {"rids": run_ids},
            ).mappings().all()
            if run_ids
            else []
        )
    return {"runs": [dict(r) for r in runs], "results": [dict(x) for x in results]}


@app.post("/v1/ai/analyze")
def live_analyze_intel(
    body: LiveIntelAnalyzeRequest,
    authorization: str | None = Header(default=None),
) -> Any:
    _check_admin_token(authorization)
    try:
        with get_session() as session:
            return analyze_live_intel(
                session,
                title=body.title,
                content_text=body.content_text,
                thscode=body.thscode,
                company_name=body.company_name,
                source_channel=body.source_channel,
                publisher=body.publisher,
                commit=body.commit,
                target_event_id=body.target_event_id,
                force_new_event=body.force_new_event,
                url=body.url,
                disclose_time=body.disclose_time,
                use_llm=body.use_llm,
            )
    except ValueError as exc:
        return _error_response(400, "NOT_FOUND", str(exc))


@app.post("/v1/live/fetch")
def live_fetch_external(
    body: LiveFetchRequest,
    authorization: str | None = Header(default=None),
    x_fault_profile: str | None = Header(default=None, alias="X-Fault-Profile"),
) -> Any:
    _check_admin_token(authorization)
    clean_q = body.query.strip()
    target = resolve_query_target(clean_q, explicit_thscode=body.thscode)
    ifind_res = search_live_ifind_intel(
        clean_q,
        thscode=target.get("thscode"),
        notice_size=body.notice_size,
        news_size=body.news_size,
        fault_profile=x_fault_profile,
    )
    eff_target = ifind_res.get("target") or target
    eff_code = eff_target.get("thscode")
    eff_name = eff_target.get("company_name") or eff_target.get("search_keyword") or clean_q
    market = fetch_live_fuyao_market(
        eff_code,
        company_name=eff_name,
        fault_profile=x_fault_profile,
    )
    run_id = f"live_fetch_{os.getpid()}"
    with get_session() as session:
        log_live_fetch_status(
            session,
            run_id=run_id,
            source_name="ifind_mcp_live",
            target_key=eff_code or eff_name,
            ok=bool(ifind_res.get("ok")),
            record_count=len(ifind_res.get("items") or []),
            error_code=ifind_res.get("degraded_reason") if not ifind_res.get("ok") else None,
            error_message="; ".join(ifind_res.get("errors") or []) or None,
        )
        log_live_fetch_status(
            session,
            run_id=run_id,
            source_name="fuyao_live",
            target_key=eff_code or eff_name,
            ok=(market.get("status") == "ok"),
            record_count=int(market.get("bars_count") or 0),
            error_code=market.get("status") if market.get("status") != "ok" else None,
            error_message=market.get("error"),
        )
    return {
        "ok": True,
        "query": clean_q,
        "target": eff_target,
        "market_snapshot": market,
        "items": ifind_res.get("items") or [],
        "notice_count": ifind_res.get("notice_count", 0),
        "news_count": ifind_res.get("news_count", 0),
        "degraded": bool(ifind_res.get("degraded")),
        "degraded_reason": ifind_res.get("degraded_reason"),
        "latency_ms": ifind_res.get("latency_ms", 0),
    }


@app.post("/v1/events/{event_id}/ask")
def ask_event_qa(
    event_id: str,
    body: EventAskRequest,
    authorization: str | None = Header(default=None),
    x_fault_profile: str | None = Header(default=None, alias="X-Fault-Profile"),
) -> Any:
    _check_admin_token(authorization)
    public_demo = _is_public_demo()
    try:
        with get_session() as session:
            return ask_event_assistant(
                session,
                event_id=event_id,
                question=body.question,
                fault_profile=None if public_demo else x_fault_profile,
                use_llm=body.use_llm and not public_demo,
            )
    except ValueError as exc:
        return _error_response(400, "NOT_FOUND", str(exc))


@app.post("/v1/agent/chat")
def agent_chat(
    body: AgentChatRequest,
    authorization: str | None = Header(default=None),
    x_fault_profile: str | None = Header(default=None, alias="X-Fault-Profile"),
) -> Any:
    _check_admin_token(authorization)
    try:
        with get_session() as session:
            return run_agent_chat(
                session,
                message=body.message,
                project_id=body.project_id,
                mode=body.mode,
                workflow_id=body.workflow_id,
                thscode=body.thscode,
                history=body.history,
                fault_profile=x_fault_profile,
                use_llm=body.use_llm,
            )
    except ValueError as exc:
        return _error_response(400, "BAD_REQUEST", str(exc))


@app.post("/v1/agent/chat/stream")
async def agent_chat_stream(
    body: AgentChatRequest,
    authorization: str | None = Header(default=None),
    x_fault_profile: str | None = Header(default=None, alias="X-Fault-Profile"),
) -> StreamingResponse:
    _check_admin_token(authorization)
    public_demo = _is_public_demo()
    workflow_id = body.workflow_id
    if public_demo and workflow_id != "daily_briefing":
        workflow_id = "rumor_vs_official"
    gen = astream_agent_chat(
        message=body.message,
        project_id=body.project_id,
        mode="qa" if public_demo else body.mode,
        workflow_id=workflow_id,
        thscode=body.thscode,
        history=None if public_demo else body.history,
        fault_profile=None if public_demo else x_fault_profile,
        use_llm=body.use_llm and not public_demo,
    )
    return StreamingResponse(
        gen,
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/v1/settings/reload")
def reload_settings_endpoint(
    body: SettingsReloadRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_admin_token(authorization)
    summary = reload_runtime_env()
    if body.reset_db:
        reset_engine()
    realtime_ai._ENTITY_TOKENS_CACHE = None
    return {"ok": True, "reloaded": True, "reset_db": body.reset_db, "summary": summary}


@app.post("/v1/settings/test")
def test_settings_connectivity(
    body: SettingsTestRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_admin_token(authorization)
    reload_runtime_env()
    try:
        settings = load_settings()
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "checks": {},
        }

    checks: dict[str, dict[str, Any]] = {}
    targets = ["db", "llm", "ifind", "fuyao"] if body.target == "all" else [body.target]

    if "db" in targets:
        t0 = time.perf_counter()
        try:
            db_res = check_db_health()
            checks["db"] = {
                "status": "ok" if db_res.get("ok") else "error",
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "message": f"PostgreSQL 连通正常（{db_res.get('public_tables', 0)} 张表）",
            }
        except Exception as exc:
            checks["db"] = {
                "status": "error",
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "message": f"数据库连接失败：{str(exc)[:180]}",
            }

    if "llm" in targets:
        t0 = time.perf_counter()
        if not settings.llm_api_key.strip() or settings.llm_api_key == "demo-offline-mode":
            checks["llm"] = {
                "status": "offline",
                "latency_ms": 0,
                "message": "离线演示模式或未填写 LLM_API_KEY",
            }
        else:
            try:
                base = settings.llm_base_url.rstrip("/")
                req = UrlRequest(
                    f"{base}/models",
                    headers={
                        "Authorization": f"Bearer {settings.llm_api_key}",
                        "Accept": "application/json",
                    },
                    method="GET",
                )
                with urlopen(req, timeout=8.0) as resp:
                    code = resp.getcode()
                checks["llm"] = {
                    "status": "ok" if 200 <= code < 300 else "error",
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "message": f"模型网关就绪（{settings.llm_model}）",
                }
            except Exception as exc:
                checks["llm"] = {
                    "status": "error",
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "message": f"大模型接口探测失败：{str(exc)[:180]}",
                }

    if "ifind" in targets:
        t0 = time.perf_counter()
        if not settings.ifind_mcp_key.strip() or settings.ifind_mcp_key == "demo-offline-mode":
            checks["ifind"] = {
                "status": "offline",
                "latency_ms": 0,
                "message": "离线演示模式或未填写 IFIND_MCP_KEY",
            }
        else:
            try:
                client = _build_ifind_client(timeout_sec=8.0)
                client.initialize()
                checks["ifind"] = {
                    "status": "ok",
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "message": "iFinD MCP 握手与鉴权成功",
                }
            except Exception as exc:
                checks["ifind"] = {
                    "status": "error",
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "message": f"iFinD MCP 探测失败：{str(exc)[:180]}",
                }

    if "fuyao" in targets:
        t0 = time.perf_counter()
        if not settings.hithink_finance_api_key.strip() or settings.hithink_finance_api_key == "demo-offline-mode":
            checks["fuyao"] = {
                "status": "offline",
                "latency_ms": 0,
                "message": "离线演示模式或未填写 HITHINK_FINANCE_API_KEY",
            }
        else:
            mkt = fetch_live_fuyao_market("600519.SH", days=14, timeout_sec=8.0)
            checks["fuyao"] = {
                "status": "ok" if mkt.get("status") == "ok" else "error",
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "message": (
                    f"扶摇日线返回正常（样本收盘 {mkt.get('latest_close')} 元）"
                    if mkt.get("status") == "ok"
                    else str(mkt.get("error") or "扶摇接口异常")[:180]
                ),
            }

    return {"ok": True, "checks": checks}
