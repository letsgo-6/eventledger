"""证据等级裁定、claim_type 护栏与极性识别模块（§5.1–§5.2）。"""

from __future__ import annotations

import re

AUTHORITATIVE_MEDIA: frozenset[str] = frozenset(
    {
        "财联社",
        "新浪财经",
        "证券之星",
        "东方财富",
        "同花顺财经",
        "集微网",
        "中财网",
        "凤凰网财经",
        "第一财经",
        "证券时报",
        "上海证券报",
        "中国证券报",
    }
)

_TIER_ORDER = ("E1", "E2", "E3", "E4", "E5")
_SUBJECTIVE_RE = re.compile(r"(预计|有望|看好|或将|可能|建议|龙头|大牛股|预期|测算)")
_NAMED_SOURCE_RE = re.compile(r"(公告|董秘|董事会|交易所|互动易|回复|表示|披露|澄清|称)")
_RUMOR_MARKER_RE = re.compile(r"(传闻|小作文|网传|据传|传言|股吧|微信群|市场猜测)")
_DENY_RE = re.compile(r"(不属实|不实|否认|辟谣|不存在|未发生|未与.*合作|尚无实质落地|尚未签署|无.*情形)")
_CORRECT_RE = re.compile(r"(更正|差错更正|追溯重述|追溯调整|调整为|更正后)")


def downgrade_tier(tier: str) -> str:
    """降一档（E5 不再降）。"""
    idx = _TIER_ORDER.index(tier)
    return _TIER_ORDER[min(idx + 1, len(_TIER_ORDER) - 1)]


def compute_evidence_tier(
    *,
    source_channel: str,
    publisher: str,
    title: str,
    content_text: str,
    title_only: bool,
    language: str,
    has_quant: bool,
) -> str | None:
    """按规则表计算 evidence_tier；英文/海外未处理材料返回 None。"""
    if language == "en":
        return None

    combined = f"{title}\n{content_text}"

    if source_channel in ("ifind_notice", "demo_notice"):
        base_tier = "E1" if has_quant else "E2"
    elif source_channel == "kuaicha_notice_meta":
        # 仅标题公告元数据：基础按官方无量化 E2，受 title_only 规则再降一档 -> E3
        base_tier = "E2"
    elif source_channel == "ifind_qa":
        base_tier = "E2"
    else:
        is_rumor_only = bool(_RUMOR_MARKER_RE.search(combined)) and not (
            "澄清" in title or "否认" in title or "公告" in combined
        )
        if is_rumor_only and publisher not in AUTHORITATIVE_MEDIA:
            base_tier = "E5"
        elif is_rumor_only and ("股吧" in publisher or "微信" in publisher or "传闻" in title):
            base_tier = "E5"
        elif publisher in AUTHORITATIVE_MEDIA and _NAMED_SOURCE_RE.search(combined):
            base_tier = "E3"
        elif publisher in ("雪球", "微信公众号", "百度百家号", "东方财富财富号") and not _NAMED_SOURCE_RE.search(
            combined
        ):
            base_tier = "E5"
        else:
            base_tier = "E4"

    if title_only:
        return downgrade_tier(base_tier)
    return base_tier


def guard_claim_type(
    proposed_type: str,
    evidence_tier: str | None,
    quote: str,
    has_quant: bool,
) -> str:
    """执行 §5.1 规则护栏：E4/E5 不得判 fact；主观评价无可核验量化不得判 fact。"""
    allowed = {"fact", "opinion", "inference", "rumor"}
    ct = proposed_type if proposed_type in allowed else "inference"

    if evidence_tier == "E5":
        return "rumor"
    if evidence_tier == "E4" and ct == "fact":
        return "rumor" if _RUMOR_MARKER_RE.search(quote) else "inference"
    if ct == "fact" and _SUBJECTIVE_RE.search(quote) and not has_quant:
        return "inference"
    return ct


def classify_polarity(text: str) -> str:
    """识别断言极性（deny / correct / affirm / neutral）。"""
    if _CORRECT_RE.search(text):
        return "correct"
    if _DENY_RE.search(text):
        return "deny"
    if any(k in text for k in ("确认", "公告", "已签署", "推进", "正常", "实现", "获批", "实现营业收入")):
        return "affirm"
    return "neutral"
