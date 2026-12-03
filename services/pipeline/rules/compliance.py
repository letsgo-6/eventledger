"""数字后置校验与投顾合规词表拦截模块（§6.6 / §10.4）。

要求：
1. 结论文本中的任何数值（亿元/万元/元/百分比等）必须可回溯至源引文，禁止幻觉数字；
2. 拦截买入/卖出/目标价/预计上涨等投顾建议表述，同时区分客观事实（如“股东减持”“实控人增持”）。
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

_NUMBER_TOKEN_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|元|%|倍|家|年|月|天)?")

_UNIT_MULT = {
    "元": Decimal("1"),
    "万元": Decimal("10000"),
    "亿元": Decimal("100000000"),
}

# 禁止出现的投顾建议词（精确区分事实与建议）
FORBIDDEN_ADVISORY_TERMS: tuple[str, ...] = (
    "建议买入",
    "建议卖出",
    "强烈推荐",
    "推荐买入",
    "目标价",
    "看涨至",
    "看跌至",
    "预计上涨",
    "预计下跌",
    "建议配置",
    "建议增持",
    "建议减持",
    "买入评级",
    "卖出评级",
    "逢低吸纳",
    "抄底",
)

# 上下文豁免：若匹配词紧接在客观报道引用中（如“维持……买入评级”研报观点摘录），仍建议在总结层避免使用
_ALLOWED_FACT_PATTERNS: tuple[str, ...] = (
    "股东减持",
    "高管减持",
    "增持计划",
    "回购增持",
)


def _extract_numeric_forms(text: str) -> list[tuple[str, Decimal | None]]:
    forms: list[tuple[str, Decimal | None]] = []
    for m in _NUMBER_TOKEN_RE.finditer(text):
        raw = m.group(0).strip()
        num_str = m.group(1).replace(",", "")
        unit = m.group(2) or ""
        # 跳过纯年份（如 2025/2026）和常见编号（如 v1/v2、24小时）的误报校验
        if unit in ("年", "月", "天"):
            continue
        if not unit and re.fullmatch(r"20\d{2}", num_str):
            continue
        if not unit and len(num_str) <= 1:
            continue
        try:
            val = Decimal(num_str)
            if unit in _UNIT_MULT:
                val = val * _UNIT_MULT[unit]
        except InvalidOperation:
            val = None
        forms.append((raw, val))
    return forms


def verify_summary_numbers(summary_text: str, source_quotes: list[str]) -> tuple[bool, list[str]]:
    """逐数字回查源引文；若存在不可溯源数字则返回 (False, unverified_list)。"""
    if not summary_text.strip():
        return False, ["empty_summary"]

    combined_source = "\n".join(source_quotes)
    source_forms = _extract_numeric_forms(combined_source)
    source_raw_norm = {r.replace(",", "") for r, _ in source_forms}
    source_decimals = {d for _, d in source_forms if d is not None}

    unverified: list[str] = []
    for raw, dec in _extract_numeric_forms(summary_text):
        norm = raw.replace(",", "")
        if norm in source_raw_norm or norm in combined_source.replace(",", ""):
            continue
        if dec is not None and dec in source_decimals:
            continue
        # 也允许匹配纯数字前缀（例如源文“150.82亿元”匹配“150.82亿”）
        digits_only = re.match(r"\d+(?:\.\d+)?", norm)
        if digits_only and digits_only.group(0) in combined_source.replace(",", ""):
            continue
        unverified.append(raw)

    return len(unverified) == 0, unverified


def check_compliance(text: str) -> tuple[bool, list[str]]:
    """检查文本是否触犯投顾合规词表；客观事实词（如股东减持）不被误杀。"""
    if not text:
        return True, []

    sanitized = text
    for allowed in _ALLOWED_FACT_PATTERNS:
        sanitized = sanitized.replace(allowed, "")

    violations = [term for term in FORBIDDEN_ADVISORY_TERMS if term in sanitized]
    return len(violations) == 0, violations
