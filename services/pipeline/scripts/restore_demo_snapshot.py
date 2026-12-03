"""离线演示快照导出与一键恢复脚本（DEMO_MODE=true，零外部密钥）。

用法：
- 导出脱敏结构化 LLM 缓存快照：python -m scripts.restore_demo_snapshot --export
- 一键恢复（迁移 + 缓存快照导入 + DEMO_MODE 全链路构建）：python -m scripts.restore_demo_snapshot
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_ROOT = REPO_ROOT / "services" / "pipeline"
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from app.db import check_db_health, get_session, run_migrations  # noqa: E402
from pipeline.human_ops import human_override_event  # noqa: E402
from pipeline.runner import execute_pipeline  # noqa: E402
from pipeline.s0_ingest import FIXTURES_DIR  # noqa: E402

from pipeline.s8_notices import run_s8_notices  # noqa: E402

DEMO_CORRECTION_EVENT = "evt_demo008_earnings_01"

SNAPSHOT_PATH = REPO_ROOT / "data" / "fixtures" / "llm_cache_snapshot.json"


def export_cache_snapshot() -> int:
    with get_session() as s:
        rows = s.execute(
            text(
                """
                SELECT cache_key, task, prompt_version, model, input_hash,
                       output_json, tokens_in, tokens_out
                FROM llm_cache
                ORDER BY task ASC, prompt_version ASC, cache_key ASC
                """
            )
        ).mappings().all()

    items = [dict(r) for r in rows]
    payload = {
        "snapshot_version": "b4_v1",
        "exported_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(items),
        "items": items,
    }
    SNAPSHOT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"EXPORTED llm_cache_snapshot: count={len(items)} -> {SNAPSHOT_PATH}")
    return 0


def _seed_demo_correction(run_id: str) -> None:
    actor = "demo-reviewer"
    with get_session() as session:
        existing = session.execute(
            text("SELECT 1 FROM human_overrides WHERE target_id = :event_id AND actor = :actor AND locked"),
            {"event_id": DEMO_CORRECTION_EVENT, "actor": actor},
        ).first()
        if existing:
            return
        human_override_event(
            session,
            event_id=DEMO_CORRECTION_EVENT,
            state="corroborated",
            one_liner="公告披露的是截至期末累计投入 560 万元，本期新增金额尚待披露。",
            reason_code="wrong_type",
            note="原规则把累计金额视为已确认的当期投入，人工复核后保留累计口径。",
            actor=actor,
        )
        run_s8_notices(session, run_id=run_id, stable_demo=True)


def restore_snapshot_and_build(*, run_build: bool = True) -> int:
    os.environ["DEMO_MODE"] = "true"
    t0 = time.perf_counter()

    applied = run_migrations()
    print(f"[1/4] 迁移完成: {applied or '已存在最新结构'}")

    if SNAPSHOT_PATH.is_file():
        snap = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        items: list[dict[str, Any]] = snap.get("items", [])
        if items:
            with get_session() as s:
                s.execute(
                    text(
                        """
                        INSERT INTO llm_cache (
                            cache_key, task, prompt_version, model, input_hash,
                            output_json, tokens_in, tokens_out
                        )
                        SELECT v.cache_key, v.task, v.prompt_version, v.model, v.input_hash,
                               v.output_json, v.tokens_in, v.tokens_out
                        FROM jsonb_to_recordset(CAST(:rows_json AS jsonb)) AS v(
                            cache_key TEXT, task TEXT, prompt_version TEXT, model TEXT,
                            input_hash TEXT, output_json JSONB, tokens_in INTEGER, tokens_out INTEGER
                        )
                        ON CONFLICT (cache_key) DO NOTHING
                        """
                    ),
                    {"rows_json": json.dumps(items, ensure_ascii=False)},
                )
        print(f"[2/4] 离线缓存快照导入完成: count={len(items)}")
    else:
        print("[2/4] 未发现缓存快照文件，跳过缓存预热")

    build_failed = False
    if run_build:
        use_llm_cache = (FIXTURES_DIR / "raw_docs.jsonl").is_file()
        res = execute_pipeline(scope="all", use_llm=use_llm_cache, stable_demo_notices=not use_llm_cache)
        build_failed = res["status"] == "failed"
        if not build_failed and not use_llm_cache:
            _seed_demo_correction(res["run_id"])
        print(f"[3/4] 离线 DEMO_MODE 管线执行完成: run_id={res['run_id']}, status={res['status']}")
    else:
        print("[3/4] 按参数跳过全量重跑")

    health = check_db_health()
    elapsed = round(time.perf_counter() - t0, 2)
    print(f"[4/4] 数据库健康校验 ok={health.get('ok')} tables={health.get('public_tables')} 耗时={elapsed}s")
    return 0 if health.get("ok") and not build_failed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EventLedger 离线快照导出与恢复")
    parser.add_argument("--export", action="store_true", help="导出 llm_cache 至离线快照")
    parser.add_argument("--skip-build", action="store_true", help="仅恢复迁移与缓存，不执行全量 pipeline")
    args = parser.parse_args(argv)

    if args.export:
        return export_cache_snapshot()
    return restore_snapshot_and_build(run_build=not args.skip_build)


if __name__ == "__main__":
    raise SystemExit(main())
