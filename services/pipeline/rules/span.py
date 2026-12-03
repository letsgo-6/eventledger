"""Span 校验与定位模块（不变量 #2：无 span 不 claim）。

Python str 索引天然以 Unicode 码点计，与 PostgreSQL / 前端 [...str] 切片一致。
"""

from __future__ import annotations

import re


def verify_span(content_text: str, quote: str, span_start: int, span_end: int) -> bool:
    """严格校验 quote 是否精确等于 content_text[span_start:span_end]。"""
    if not content_text or not quote:
        return False
    if span_start < 0 or span_end <= span_start or span_end > len(content_text):
        return False
    return content_text[span_start:span_end] == quote


def locate_quote_span(content_text: str, quote: str) -> tuple[int, int, str] | None:
    """在 content_text 中定位 quote，返回 (span_start, span_end, exact_quote)。

    若精确子串查找失败，仅允许在空白/换行折叠等价的前提下还原原文切片；
    绝不返回近似或错位偏移。找不到返回 None。
    """
    if not content_text or not quote:
        return None

    clean_quote = quote.strip()
    if not clean_quote:
        return None

    idx = content_text.find(clean_quote)
    if idx != -1:
        end = idx + len(clean_quote)
        return idx, end, content_text[idx:end]

    # 仅处理模型折叠了连续空白/换行的情况：把空白序列映射到 \s+ 正则回查原文本
    parts = [re.escape(part) for part in clean_quote.split()]
    if not parts:
        return None
    pattern = r"\s*".join(parts) if len(parts) <= 20 else r"\s+".join(parts)
    try:
        match = re.search(pattern, content_text)
    except re.error:
        return None
    if match:
        start, end = match.span()
        if end > start:
            return start, end, content_text[start:end]
    return None
