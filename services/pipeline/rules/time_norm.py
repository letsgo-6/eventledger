"""时间归一化与模糊相对时间推断模块。

所有数据库存储时间均为 UTC；若事件时间由相对词（近期/近日等）基于披露时间推算，
则标记 is_inferred_time=True，前端统一加“约”提示。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import re

_ABS_DATE_CN_RE = re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_ABS_DATE_ISO_RE = re.compile(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})")
_RELATIVE_OFFSETS: tuple[tuple[str, int], ...] = (
    ("今日", 0),
    ("当日", 0),
    ("今天", 0),
    ("昨日", -1),
    ("昨天", -1),
    ("日前", -2),
    ("近日", -2),
    ("近期", -3),
    ("不久前", -7),
    ("此前", -7),
)


def parse_disclose_time(raw: str | None) -> datetime | None:
    """解析披露时间为 UTC aware datetime。"""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        m = _ABS_DATE_ISO_RE.search(text)
        if not m:
            return None
        try:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=UTC)
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def infer_event_time(text: str, disclose_time: datetime | None) -> tuple[datetime | None, bool]:
    """从文本提取事件发生时间，并返回 (event_time_utc, is_inferred_time)。

    优先级：
    1. 文本中明确出现的绝对日期（跳过常见文末落款或遥远历史引用，取首个有效日期）；
    2. 模糊相对时间词 + disclose_time 锚点推算（is_inferred_time=True）；
    3. 均无则返回 (None, False)。
    """
    if not text:
        return None, False

    for regex in (_ABS_DATE_CN_RE, _ABS_DATE_ISO_RE):
        m = regex.search(text)
        if m:
            year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
            try:
                dt = datetime(year, month, day, tzinfo=UTC)
                return dt, False
            except ValueError:
                pass

    if disclose_time is not None:
        for keyword, delta_days in _RELATIVE_OFFSETS:
            if keyword in text:
                return disclose_time + timedelta(days=delta_days), True

    return None, False
