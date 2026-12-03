"""结构化 LLM 客户端：支持 llm_cache 缓存、Schema 严格校验、2 次重试、故障注入与全量审计。"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any

import jsonschema
from openai import APITimeoutError, OpenAI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import load_settings

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


@dataclass(frozen=True)
class ExtractionResult:
    claims: list[dict[str, Any]]
    degraded: bool
    error_code: str | None
    from_cache: bool
    tokens_in: int
    tokens_out: int
    latency_ms: int


@dataclass(frozen=True)
class StructuredCallResult:
    task: str
    prompt_version: str
    model: str
    cache_key: str
    input_hash: str
    input_excerpt: str
    output_json: dict[str, Any] | None
    degraded: bool
    error_code: str | None
    from_cache: bool
    tokens_in: int
    tokens_out: int
    latency_ms: int


def load_prompt(name: str = "claim_extract_v1.json") -> dict[str, Any]:
    path = PROMPTS_DIR / name
    return json.loads(path.read_text(encoding="utf-8"))


def _strip_code_fence(raw: str) -> str:
    txt = raw.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return txt


def run_structured_prompt(
    *,
    prompt_file: str,
    user_payload: str,
    cached_outputs: dict[str, dict[str, Any]] | None = None,
    fault_profile: str | None = None,
    max_tokens: int = 800,
    client: OpenAI | None = None,
) -> StructuredCallResult:
    """通用结构化提示词调用（带缓存预查、Schema 校验、2 次重试与故障注入）。"""
    settings = load_settings()
    prompt_cfg = load_prompt(prompt_file)
    prompt_id = prompt_cfg["id"]
    prompt_version = prompt_cfg["version"]
    schema = prompt_cfg["schema"]
    model = settings.llm_model

    active_fault = (fault_profile or os.environ.get("FAULT_PROFILE") or "").strip().upper()
    input_hash = hashlib.sha256(user_payload.encode("utf-8")).hexdigest()
    cache_key = f"{prompt_id}:{prompt_version}:{model}:{input_hash}"

    if active_fault == "LLM_TIMEOUT":
        return StructuredCallResult(
            task=prompt_id,
            prompt_version=prompt_version,
            model=model,
            cache_key=cache_key,
            input_hash=input_hash,
            input_excerpt=user_payload[:300],
            output_json=None,
            degraded=True,
            error_code="LLM_TIMEOUT",
            from_cache=False,
            tokens_in=0,
            tokens_out=0,
            latency_ms=0,
        )

    if active_fault == "LLM_INVALID_JSON":
        return StructuredCallResult(
            task=prompt_id,
            prompt_version=prompt_version,
            model=model,
            cache_key=cache_key,
            input_hash=input_hash,
            input_excerpt=user_payload[:300],
            output_json=None,
            degraded=True,
            error_code="LLM_INVALID_OUTPUT",
            from_cache=False,
            tokens_in=0,
            tokens_out=0,
            latency_ms=0,
        )

    if cached_outputs is not None and cache_key in cached_outputs and active_fault != "CACHE_MISS":
        return StructuredCallResult(
            task=prompt_id,
            prompt_version=prompt_version,
            model=model,
            cache_key=cache_key,
            input_hash=input_hash,
            input_excerpt=user_payload[:300],
            output_json=cached_outputs[cache_key],
            degraded=False,
            error_code=None,
            from_cache=True,
            tokens_in=0,
            tokens_out=0,
            latency_ms=1,
        )

    if settings.llm_api_key == "demo-offline-mode":
        return StructuredCallResult(
            task=prompt_id,
            prompt_version=prompt_version,
            model=model,
            cache_key=cache_key,
            input_hash=input_hash,
            input_excerpt=user_payload[:300],
            output_json=None,
            degraded=True,
            error_code="LLM_OFFLINE_CACHE_MISS",
            from_cache=False,
            tokens_in=0,
            tokens_out=0,
            latency_ms=0,
        )

    llm_client = client or OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        timeout=30.0,
    )

    last_error = "LLM_INVALID_OUTPUT"
    total_tokens_in = 0
    total_tokens_out = 0
    start_ts = time.perf_counter()

    for attempt in range(3):
        try:
            resp = llm_client.chat.completions.create(
                model=model,
                temperature=0.0,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": prompt_cfg["system_prompt"]},
                    {"role": "user", "content": user_payload},
                ],
            )
            if resp.usage:
                total_tokens_in += int(resp.usage.prompt_tokens or 0)
                total_tokens_out += int(resp.usage.completion_tokens or 0)
            raw_content = resp.choices[0].message.content or ""
            parsed = json.loads(_strip_code_fence(raw_content))
            jsonschema.validate(instance=parsed, schema=schema)
            latency_ms = int((time.perf_counter() - start_ts) * 1000)
            return StructuredCallResult(
                task=prompt_id,
                prompt_version=prompt_version,
                model=model,
                cache_key=cache_key,
                input_hash=input_hash,
                input_excerpt=user_payload[:300],
                output_json=parsed,
                degraded=False,
                error_code=None,
                from_cache=False,
                tokens_in=total_tokens_in,
                tokens_out=total_tokens_out,
                latency_ms=latency_ms,
            )
        except APITimeoutError:
            last_error = "LLM_TIMEOUT"
        except (json.JSONDecodeError, jsonschema.ValidationError, KeyError, IndexError, TypeError):
            last_error = "LLM_INVALID_OUTPUT"
        except Exception:
            last_error = "LLM_TIMEOUT"
        if attempt < 2:
            time.sleep(0.4)

    latency_ms = int((time.perf_counter() - start_ts) * 1000)
    return StructuredCallResult(
        task=prompt_id,
        prompt_version=prompt_version,
        model=model,
        cache_key=cache_key,
        input_hash=input_hash,
        input_excerpt=user_payload[:300],
        output_json=None,
        degraded=True,
        error_code=last_error,
        from_cache=False,
        tokens_in=total_tokens_in,
        tokens_out=total_tokens_out,
        latency_ms=latency_ms,
    )


def judge_merge_with_llm(
    *,
    left_summary: str,
    right_summary: str,
    cached_outputs: dict[str, dict[str, Any]] | None = None,
    fault_profile: str | None = None,
    client: OpenAI | None = None,
) -> StructuredCallResult:
    payload = f"【文档A】\n{left_summary}\n\n【文档B】\n{right_summary}"
    return run_structured_prompt(
        prompt_file="merge_judge_v1.json",
        user_payload=payload,
        cached_outputs=cached_outputs,
        fault_profile=fault_profile,
        max_tokens=400,
        client=client,
    )


def confirm_conflict_with_llm(
    *,
    left_claim_text: str,
    right_claim_text: str,
    cached_outputs: dict[str, dict[str, Any]] | None = None,
    fault_profile: str | None = None,
    client: OpenAI | None = None,
) -> StructuredCallResult:
    payload = f"【断言A（左侧）】\n{left_claim_text}\n\n【断言B（右侧）】\n{right_claim_text}"
    return run_structured_prompt(
        prompt_file="conflict_confirm_v1.json",
        user_payload=payload,
        cached_outputs=cached_outputs,
        fault_profile=fault_profile,
        max_tokens=400,
        client=client,
    )


def synthesize_summary_with_llm(
    *,
    event_context: str,
    cached_outputs: dict[str, dict[str, Any]] | None = None,
    fault_profile: str | None = None,
    client: OpenAI | None = None,
) -> StructuredCallResult:
    return run_structured_prompt(
        prompt_file="summary_v1.json",
        user_payload=event_context,
        cached_outputs=cached_outputs,
        fault_profile=fault_profile,
        max_tokens=800,
        client=client,
    )


def _write_audit(
    session: Session | None,
    *,
    run_id: str | None,
    actor: str,
    action: str,
    target_type: str,
    target_id: str,
    prompt_id: str,
    prompt_version: str,
    model: str,
    input_digest: str,
    input_excerpt: str,
    output_json: dict[str, Any],
    confidence: float | None,
    latency_ms: int,
    tokens_in: int,
    tokens_out: int,
) -> None:
    if session is None:
        return
    session.execute(
        text(
            """
            INSERT INTO audit_log (
                run_id, actor, action, target_type, target_id,
                prompt_id, prompt_version, model, input_digest, input_excerpt,
                output_json, confidence, latency_ms, tokens_in, tokens_out
            ) VALUES (
                :run_id, :actor, :action, :target_type, :target_id,
                :prompt_id, :prompt_version, :model, :input_digest, :input_excerpt,
                CAST(:output_json AS jsonb), :confidence, :latency_ms, :tokens_in, :tokens_out
            )
            """
        ),
        {
            "run_id": run_id,
            "actor": actor,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "prompt_id": prompt_id,
            "prompt_version": prompt_version,
            "model": model,
            "input_digest": input_digest,
            "input_excerpt": input_excerpt[:300],
            "output_json": json.dumps(output_json, ensure_ascii=False),
            "confidence": confidence,
            "latency_ms": latency_ms,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
        },
    )


def extract_claims_with_llm(
    *,
    doc_id: str,
    title: str,
    content_text: str,
    company_name: str,
    publisher: str,
    disclose_date: str,
    session: Session | None = None,
    run_id: str | None = None,
    fault_profile: str | None = None,
    client: OpenAI | None = None,
) -> ExtractionResult:
    """调用 DeepSeek 抽取结构化原子断言，带缓存、Schema 校验与全量审计。"""
    clipped_text = content_text[:2800]
    user_payload = (
        f"标的：{company_name}\n"
        f"发布方：{publisher}\n"
        f"披露日期：{disclose_date}\n"
        f"标题：{title}\n"
        f"正文：\n{clipped_text}"
    )

    cached_map: dict[str, dict[str, Any]] | None = None
    if session is not None:
        settings = load_settings()
        prompt_cfg = load_prompt("claim_extract_v1.json")
        ih = hashlib.sha256(user_payload.encode("utf-8")).hexdigest()
        ck = f"{prompt_cfg['id']}:{prompt_cfg['version']}:{settings.llm_model}:{ih}"
        row = session.execute(
            text("SELECT output_json FROM llm_cache WHERE cache_key = :k"), {"k": ck}
        ).mappings().first()
        if row and isinstance(row["output_json"], dict):
            cached_map = {ck: row["output_json"]}

    res = run_structured_prompt(
        prompt_file="claim_extract_v1.json",
        user_payload=user_payload,
        cached_outputs=cached_map,
        fault_profile=fault_profile,
        max_tokens=1200,
        client=client,
    )

    if res.degraded or res.output_json is None:
        _write_audit(
            session,
            run_id=run_id,
            actor="llm",
            action="claim_extract_failed",
            target_type="raw_doc",
            target_id=doc_id,
            prompt_id=res.task,
            prompt_version=res.prompt_version,
            model=res.model,
            input_digest=res.input_hash,
            input_excerpt=res.input_excerpt,
            output_json={"error_code": res.error_code},
            confidence=None,
            latency_ms=res.latency_ms,
            tokens_in=res.tokens_in,
            tokens_out=res.tokens_out,
        )
        return ExtractionResult([], True, res.error_code, False, res.tokens_in, res.tokens_out, res.latency_ms)

    claims = res.output_json.get("claims", [])
    if session is not None and not res.from_cache:
        session.execute(
            text(
                """
                INSERT INTO llm_cache (cache_key, task, prompt_version, model, input_hash, output_json, tokens_in, tokens_out)
                VALUES (:k, :task, :pv, :m, :ih, CAST(:oj AS jsonb), :ti, :to)
                ON CONFLICT (cache_key) DO NOTHING
                """
            ),
            {
                "k": res.cache_key,
                "task": res.task,
                "pv": res.prompt_version,
                "m": res.model,
                "ih": res.input_hash,
                "oj": json.dumps(res.output_json, ensure_ascii=False),
                "ti": res.tokens_in,
                "to": res.tokens_out,
            },
        )

    _write_audit(
        session,
        run_id=run_id,
        actor="llm_cache" if res.from_cache else "llm",
        action="claim_extract",
        target_type="raw_doc",
        target_id=doc_id,
        prompt_id=res.task,
        prompt_version=res.prompt_version,
        model=res.model,
        input_digest=res.input_hash,
        input_excerpt=res.input_excerpt,
        output_json=res.output_json,
        confidence=claims[0].get("confidence") if claims else None,
        latency_ms=res.latency_ms,
        tokens_in=res.tokens_in,
        tokens_out=res.tokens_out,
    )
    return ExtractionResult(claims, False, None, res.from_cache, res.tokens_in, res.tokens_out, res.latency_ms)
