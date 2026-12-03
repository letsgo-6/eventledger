"""S8 通知阶段：关注 fan-out 与 24 小时变更合并（§4.1 / §7.2）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def compute_merge_bucket_key(event_id: str, dt_utc: datetime) -> str:
    """按 Asia/Shanghai 自然日生成 24h 合并键，同事件 24h 内多次变更归并到同一条通知。"""
    shanghai_dt = dt_utc.astimezone(UTC) + timedelta(hours=8)
    return f"{event_id}:{shanghai_dt.strftime('%Y-%m-%d')}"


def run_s8_notices(session: Session, *, run_id: str, stable_demo: bool = False) -> dict[str, Any]:
    """为关注事件或核心状态翻转/更正/冲突事件生成并合并通知。"""
    # 1. 确保默认关注核心澄清/更正/框架链标的（若用户尚未配置 watches）
    existing_watches = session.execute(text("SELECT target_type, target_id FROM watches")).mappings().all()
    if not existing_watches:
        core_entities = session.execute(
            text("SELECT entity_id FROM watchlist WHERE role = 'core_chain'")
        ).mappings().all()
        if core_entities:
            session.execute(
                text(
                    """
                    INSERT INTO watches (target_type, target_id)
                    VALUES ('entity', :tid)
                    ON CONFLICT (target_type, target_id) DO NOTHING
                    """
                ),
                [{"tid": r["entity_id"]} for r in core_entities],
            )

    watched_entities = {
        r["target_id"]
        for r in session.execute(text("SELECT target_id FROM watches WHERE target_type = 'entity'")).mappings()
    }
    watched_events = {
        r["target_id"]
        for r in session.execute(text("SELECT target_id FROM watches WHERE target_type = 'event'")).mappings()
    }

    # 2. 查询存在演进版本或关键状态翻转的事件
    events = session.execute(
        text(
            """
            SELECT e.event_id, e.primary_entity_id, e.title, e.one_liner, e.state,
                   e.is_stale, e.current_version_no, e.last_update_time,
                   COALESCE((SELECT COUNT(*) FROM conflicts c WHERE c.event_id = e.event_id AND c.status = 'open'), 0) AS open_conflicts
            FROM events e
            ORDER BY e.last_update_time DESC
            """
        )
    ).mappings().all()

    versions = session.execute(
        text(
            """
            SELECT event_id, version_no, state_before, state_after, one_liner_before, one_liner_after
            FROM event_versions
            ORDER BY event_id, version_no ASC
            """
        )
    ).mappings().all()
    versions_by_evt: dict[str, list[dict[str, Any]]] = {}
    for v in versions:
        versions_by_evt.setdefault(v["event_id"], []).append(dict(v))

    today_bucket_suffix = compute_merge_bucket_key("x", datetime.now(UTC)).split(":")[1]
    existing_buckets = {
        (r["event_id"] if stable_demo else r["merge_bucket_key"]): dict(r)
        for r in session.execute(
            text("SELECT notice_id, event_id, merge_bucket_key, version_no FROM notices ORDER BY notice_id")
        ).mappings()
    }

    notices_created = 0
    notices_merged = 0

    for ev in events:
        eid = ev["event_id"]
        is_watched = (eid in watched_events) or (ev["primary_entity_id"] in watched_entities)
        ev_versions = versions_by_evt.get(eid, [])
        has_flip = len(ev_versions) >= 2
        is_notable = ev["state"] in ("denied", "corrected", "disputed") or ev["is_stale"] or ev["open_conflicts"] > 0

        if not (is_watched or has_flip) or not (has_flip or is_notable):
            continue

        latest_v = ev_versions[-1] if ev_versions else None
        prev_v = ev_versions[-2] if len(ev_versions) >= 2 else None

        if ev["state"] == "denied":
            ctype = "denied"
        elif ev["state"] == "corrected":
            ctype = "corrected"
        elif ev["open_conflicts"] > 0 or ev["state"] == "disputed":
            ctype = "new_conflict"
        elif ev["is_stale"]:
            ctype = "stale"
        elif has_flip:
            ctype = "state_flip"
        else:
            ctype = "new_e1"

        summary_before = (
            f"[{prev_v['state_after']}] {prev_v['one_liner_after']}"
            if prev_v
            else (f"[{latest_v['state_before']}] {latest_v['one_liner_before']}" if latest_v and latest_v.get("state_before") else "初始线索观察")
        )
        summary_after = f"[{ev['state']}] {ev['one_liner']}"
        bucket_key = f"{eid}:{today_bucket_suffix}"

        notice_key = eid if stable_demo else bucket_key
        if notice_key in existing_buckets:
            ex = existing_buckets[notice_key]
            if ex["version_no"] != int(ev["current_version_no"]):
                session.execute(
                    text(
                        """
                        UPDATE notices
                        SET trigger_count = trigger_count + 1,
                            version_no = :vno,
                            change_type = :ct,
                            summary_before = :sb,
                            summary_after = :sa,
                            is_read = FALSE
                        WHERE notice_id = :nid
                        """
                    ),
                    {
                        "vno": int(ev["current_version_no"]),
                        "ct": ctype,
                        "sb": summary_before,
                        "sa": summary_after,
                        "nid": ex["notice_id"],
                    },
                )
                notices_merged += 1
        else:
            session.execute(
                text(
                    """
                    INSERT INTO notices (
                        event_id, version_no, merge_bucket_key, change_type,
                        summary_before, summary_after, trigger_count, is_read
                    ) VALUES (
                        :eid, :vno, :mbk, :ct, :sb, :sa, 1, FALSE
                    )
                    """
                ),
                {
                    "eid": eid,
                    "vno": int(ev["current_version_no"]),
                    "mbk": bucket_key,
                    "ct": ctype,
                    "sb": summary_before,
                    "sa": summary_after,
                },
            )
            notices_created += 1

    return {
        "status": "ok",
        "notices_created": notices_created,
        "notices_merged_24h": notices_merged,
    }
