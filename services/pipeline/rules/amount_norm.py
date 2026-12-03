"""金额解析与口径归一化模块（§5.7）。

要求：
- 金额统一用 Decimal（单位元），保留原始字符串 amount_raw；
- 区间金额不取中值，amount_decimal 置 None；
- amount_scope 必填（new / cumulative / framework / intent / unknown），无法判断严格填 unknown。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

_RANGE_AMOUNT_RE = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(?:万元|亿元|元)?\s*[~～\-至到]\s*(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|元)"
)
_SINGLE_AMOUNT_RE = re.compile(
    r"(?:约|达|约合|人民币|USD|\$)?\s*(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|元)"
)

_UNIT_MULTIPLIER: dict[str, Decimal] = {
    "元": Decimal("1"),
    "万元": Decimal("10000"),
    "亿元": Decimal("100000000"),
}


@dataclass(frozen=True)
class AmountInfo:
    amount_decimal: Decimal | None
    amount_raw: str
    amount_unit: str
    amount_scope: str


def detect_amount_scope(text: str) -> str:
    """识别金额口径，无法明确判断时严格返回 unknown。"""
    if any(k in text for k in ("框架协议", "框架性", "框架合同", "战略合作框架", "合作框架")):
        return "framework"
    if any(k in text for k in ("意向", "拟投资", "拟签署", "预计", "有望", "测算", "目标")):
        return "intent"
    if any(k in text for k in ("累计", "在手", "截至", "合计", "总计", "长期", "年初至报告期末")):
        return "cumulative"
    if any(k in text for k in ("新增", "本期", "本次", "单笔", "首期", "实际到账", "已到账")):
        return "new"
    return "unknown"


def parse_amount(text: str) -> AmountInfo | None:
    """从文本中解析金额与口径；区间金额不取中值，amount_decimal 返回 None。"""
    if not text:
        return None

    scope = detect_amount_scope(text)

    range_match = _RANGE_AMOUNT_RE.search(text)
    if range_match:
        return AmountInfo(
            amount_decimal=None,
            amount_raw=range_match.group(0).strip(),
            amount_unit="CNY",
            amount_scope=scope,
        )

    single_match = _SINGLE_AMOUNT_RE.search(text)
    if not single_match:
        return None

    num_str = single_match.group(1).replace(",", "")
    unit_str = single_match.group(2)
    try:
        val = Decimal(num_str) * _UNIT_MULTIPLIER[unit_str]
    except (InvalidOperation, KeyError):
        return None

    return AmountInfo(
        amount_decimal=val.quantize(Decimal("0.0001")),
        amount_raw=single_match.group(0).strip(),
        amount_unit="CNY",
        amount_scope=scope,
    )
