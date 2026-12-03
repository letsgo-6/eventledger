"""Batch 1 P0：冻结方案 A（AI 算力 / 光模块与 PCB 硬件链）真实数据源与行情快照。

产物输出至：
- data/fixtures/watchlist.json
- data/fixtures/market_snapshots.json
- data/fixtures/raw_docs.jsonl
- data/fixtures/fault_samples.json
- data/fixtures/manifest.json
- data/gold/gold_seed.json

全程从环境变量读取密钥，绝不写入或打印任何明文密钥。
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_ROOT = REPO_ROOT / "services" / "pipeline"
SCRIPTS_DIR = Path(__file__).resolve().parent
for p in (PIPELINE_ROOT, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.config import load_settings  # noqa: E402
import probe_fuyao  # noqa: E402
import probe_ifind  # noqa: E402

FUYAO_BASE_URL = "https://fuyao.aicubes.cn"
START_MS = 1759248000000  # 2025-10-01 00:00:00+08:00
END_MS = 1796227200000    # 2026-12-03 00:00:00+08:00

WATCHLIST: list[dict[str, Any]] = [
    # 核心澄清 / 进展 / 框架主链（5 家）
    {"thscode": "300209.SZ", "code6": "300209", "name": "行云科技", "aliases": ["行云科技", "300209", "行云"], "subsector": "AI算力服务", "role": "core_chain"},
    {"thscode": "300476.SZ", "code6": "300476", "name": "胜宏科技", "aliases": ["胜宏科技", "300476", "胜宏"], "subsector": "AI PCB", "role": "core_chain"},
    {"thscode": "002281.SZ", "code6": "002281", "name": "光迅科技", "aliases": ["光迅科技", "002281", "光迅", "武汉光迅"], "subsector": "光模块/光器件", "role": "core_chain"},
    {"thscode": "002792.SZ", "code6": "002792", "name": "通宇通讯", "aliases": ["通宇通讯", "002792", "通宇", "佳贤通信"], "subsector": "通信/算力射频", "role": "core_chain"},
    {"thscode": "000887.SZ", "code6": "000887", "name": "中鼎股份", "aliases": ["中鼎股份", "000887", "中鼎"], "subsector": "算力液冷/机器人", "role": "core_chain"},
    # 光模块 / 光通信（5 家）
    {"thscode": "300308.SZ", "code6": "300308", "name": "中际旭创", "aliases": ["中际旭创", "300308", "旭创"], "subsector": "光模块", "role": "sector_peer"},
    {"thscode": "300502.SZ", "code6": "300502", "name": "新易盛", "aliases": ["新易盛", "300502"], "subsector": "光模块", "role": "sector_peer"},
    {"thscode": "300394.SZ", "code6": "300394", "name": "天孚通信", "aliases": ["天孚通信", "300394", "天孚"], "subsector": "光器件", "role": "sector_peer"},
    {"thscode": "000988.SZ", "code6": "000988", "name": "华工科技", "aliases": ["华工科技", "000988", "华工"], "subsector": "光模块/激光", "role": "sector_peer"},
    {"thscode": "603083.SH", "code6": "603083", "name": "剑桥科技", "aliases": ["剑桥科技", "603083", "剑桥"], "subsector": "光模块", "role": "sector_peer"},
    # AI PCB / 服务器硬件（5 家）
    {"thscode": "002463.SZ", "code6": "002463", "name": "沪电股份", "aliases": ["沪电股份", "002463", "沪电"], "subsector": "AI PCB", "role": "sector_peer"},
    {"thscode": "002916.SZ", "code6": "002916", "name": "深南电路", "aliases": ["深南电路", "002916", "深南"], "subsector": "AI PCB", "role": "sector_peer"},
    {"thscode": "688183.SH", "code6": "688183", "name": "生益电子", "aliases": ["生益电子", "688183", "生益"], "subsector": "AI PCB", "role": "sector_peer"},
    {"thscode": "601138.SH", "code6": "601138", "name": "工业富联", "aliases": ["工业富联", "601138", "富联"], "subsector": "AI服务器", "role": "sector_peer"},
    {"thscode": "000977.SZ", "code6": "000977", "name": "浪潮信息", "aliases": ["浪潮信息", "000977", "浪潮"], "subsector": "AI服务器", "role": "sector_peer"},
    # 国产算力芯片与 IDC（5 家）
    {"thscode": "688256.SH", "code6": "688256", "name": "寒武纪", "aliases": ["寒武纪", "688256"], "subsector": "AI芯片", "role": "sector_peer"},
    {"thscode": "688041.SH", "code6": "688041", "name": "海光信息", "aliases": ["海光信息", "688041", "海光"], "subsector": "AI芯片", "role": "sector_peer"},
    {"thscode": "603019.SH", "code6": "603019", "name": "中科曙光", "aliases": ["中科曙光", "603019", "曙光"], "subsector": "算力服务器", "role": "sector_peer"},
    {"thscode": "300620.SZ", "code6": "300620", "name": "光库科技", "aliases": ["光库科技", "300620", "光库"], "subsector": "光器件", "role": "sector_peer"},
    {"thscode": "300442.SZ", "code6": "300442", "name": "润泽科技", "aliases": ["润泽科技", "300442", "润泽"], "subsector": "AIDC", "role": "sector_peer"},
]

DOMAIN_PUBLISHER_MAP: dict[str, str] = {
    "cls.cn": "财联社",
    "finance.sina.com.cn": "新浪财经",
    "eastmoney.com": "东方财富",
    "caifuhao.eastmoney.com": "东方财富财富号",
    "10jqka.com.cn": "同花顺财经",
    "stock.10jqka.com.cn": "同花顺财经",
    "news.10jqka.com.cn": "同花顺财经",
    "school.10jqka.com.cn": "同花顺财经",
    "stockstar.com": "证券之星",
    "stock.stockstar.com": "证券之星",
    "wap.stockstar.com": "证券之星",
    "laoyaoba.com": "集微网",
    "cfi.net.cn": "中财网",
    "ishare.ifeng.com": "凤凰网财经",
    "baijiahao.baidu.com": "百度百家号",
    "news.qq.com": "腾讯新闻",
    "mp.weixin.qq.com": "微信公众号",
    "xueqiu.com": "雪球",
    "pilu.tianyancha.com": "天眼查披露",
    "sse.com.cn": "上交所披露",
    "static.sse.com.cn": "上交所披露",
    "szse.cn": "深交所披露",
}


def _infer_publisher(url: str, default_pub: str) -> str:
    if not url:
        return default_pub
    host = (urlparse(url).hostname or "").lower()
    for domain, label in DOMAIN_PUBLISHER_MAP.items():
        if host == domain or host.endswith("." + domain):
            return label
    return host or default_pub


def _detect_language(text: str) -> str:
    if not text.strip():
        return "zh"
    ascii_letters = sum(1 for ch in text if ("a" <= ch <= "z") or ("A" <= ch <= "Z"))
    cjk_chars = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    total = ascii_letters + cjk_chars
    if total == 0:
        return "zh"
    if ascii_letters / total > 0.45:
        return "en"
    return "zh"


def _normalize_date_to_utc(date_str: str | None) -> str | None:
    if not date_str:
        return None
    s = str(date_str).strip()
    if re.fullmatch(r"\d{10}", s):
        return datetime.fromtimestamp(int(s), tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if re.fullmatch(r"\d{13}", s):
        return datetime.fromtimestamp(int(s) / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return f"{s}T00:00:00Z"
    return None


def _match_ticker(title: str, content: str, fallback_ticker: str | None = None) -> tuple[str, str]:
    combined = f"{title}\n{content[:300]}"
    for item in WATCHLIST:
        if item["name"] in combined or item["code6"] in combined:
            return item["thscode"], item["name"]
    if fallback_ticker:
        for item in WATCHLIST:
            if item["thscode"] == fallback_ticker:
                return item["thscode"], item["name"]
    return WATCHLIST[0]["thscode"], WATCHLIST[0]["name"]


def _fetch_fuyao_snapshots(api_key: str) -> dict[str, Any]:
    results: dict[str, Any] = {}
    ok_daily = 0
    ok_fin = 0
    for item in WATCHLIST:
        code = item["thscode"]
        entry: dict[str, Any] = {
            "thscode": code,
            "name": item["name"],
            "subsector": item["subsector"],
            "daily_status": "failed",
            "financials_status": "failed",
            "bars_count": 0,
            "bars": [],
            "financials": [],
            "errors": [],
        }

        daily_url = (
            f"{FUYAO_BASE_URL}/api/a-share/prices/historical"
            f"?thscode={code}&interval=1d&start={START_MS}&end={END_MS}&adjust=forward"
        )
        for attempt in range(2):
            try:
                st, payload = probe_fuyao.fetch_json(daily_url, api_key)
                if st == 200 and payload.get("code") == 0:
                    bars = (payload.get("data") or {}).get("item") or []
                    entry["daily_status"] = "ok"
                    entry["bars_count"] = len(bars)
                    entry["bars"] = bars
                    ok_daily += 1
                    break
                entry["errors"].append(f"daily attempt {attempt+1}: http={st} code={payload.get('code')}")
            except Exception as exc:
                entry["errors"].append(f"daily attempt {attempt+1}: {exc}")
            time.sleep(0.8)

        fin_url = f"{FUYAO_BASE_URL}/api/a-share/financials/income-statements?thscode={code}&period=annual&limit=3"
        for attempt in range(2):
            try:
                st, payload = probe_fuyao.fetch_json(fin_url, api_key)
                if st == 200 and payload.get("code") == 0:
                    fin_items = (payload.get("data") or {}).get("item") or []
                    entry["financials_status"] = "ok"
                    entry["financials"] = fin_items
                    ok_fin += 1
                    break
                entry["errors"].append(f"fin attempt {attempt+1}: http={st} code={payload.get('code')}")
            except Exception as exc:
                entry["errors"].append(f"fin attempt {attempt+1}: {exc}")
            time.sleep(0.8)

        results[code] = entry
        time.sleep(0.15)

    return {
        "frozen_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "同花顺扶摇 API (https://fuyao.aicubes.cn)",
        "window": {"start_ms": START_MS, "end_ms": END_MS},
        "summary": {"total": len(WATCHLIST), "daily_ok": ok_daily, "financials_ok": ok_fin},
        "tickers": results,
    }


def _call_mcp_with_retry(
    client: probe_ifind.StreamableHttpMcpClient,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = client.call_tool(tool_name, arguments)
            if resp and not ((resp.get("result") or {}).get("isError")):
                return resp
            last_exc = RuntimeError(f"MCP tool error: {resp}")
        except Exception as exc:
            last_exc = exc
        time.sleep(1.0)
    raise RuntimeError(str(last_exc))


def _extract_mcp_text_items(resp: dict[str, Any], key: str) -> list[dict[str, Any]]:
    content = (resp.get("result") or {}).get("content") or []
    if not content:
        return []
    raw_text = content[0].get("text") or ""
    if not raw_text.strip():
        return []
    outer = json.loads(raw_text)
    data_field = outer.get("data")
    if key == "notice" and isinstance(data_field, str):
        return json.loads(data_field)
    if key == "news" and isinstance(data_field, dict) and isinstance(data_field.get("data"), str):
        return json.loads(data_field["data"])
    return []


def _collect_ifind_docs() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ds_client = probe_ifind.load_server_client("hexin-ifind-ds-mcp")
    ds_client.initialize()
    kuaicha_client = probe_ifind.load_server_client("kuaicha-enterprise-mcp")
    kuaicha_client.initialize()

    fetch_now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw_docs: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    seen_urls: set[str] = set()
    fetch_errors: list[dict[str, Any]] = []

    def _add_doc(
        *,
        ticker: str,
        company_name: str,
        source_channel: str,
        publisher: str,
        title: str,
        content_text: str,
        url: str,
        disclose_time: str | None,
        is_excerpt: bool,
        title_only: bool,
        slot_hints: list[str],
        license_note: str,
    ) -> None:
        clean_title = (title or "").strip()
        clean_text = (content_text or "").strip()
        if not clean_title and not clean_text:
            return
        if url and url in seen_urls and source_channel in ("ifind_news", "ifind_qa"):
            return

        dedup_key = hashlib.sha256(f"{clean_title}\n{clean_text}\n{url}".encode("utf-8")).hexdigest()
        if dedup_key in seen_hashes:
            return
        seen_hashes.add(dedup_key)
        if url:
            seen_urls.add(url)

        lang = _detect_language(f"{clean_title}\n{clean_text}")
        raw_docs.append(
            {
                "doc_id": f"doc_{len(raw_docs) + 1:04d}",
                "ticker": ticker,
                "company_name": company_name,
                "source_channel": source_channel,
                "publisher": publisher,
                "title": clean_title,
                "content_text": clean_text,
                "url": url,
                "disclose_time": disclose_time,
                "fetch_time": fetch_now,
                "content_hash": dedup_key,
                "is_excerpt": is_excerpt,
                "title_only": title_only,
                "language": lang,
                "slot_hints": slot_hints,
                "license_note": license_note,
            }
        )

    # 1. 按 20 家标的拉取公告片段与新闻报道
    for item in WATCHLIST:
        code = item["thscode"]
        name = item["name"]
        is_core = item["role"] == "core_chain"

        notice_query = (
            f"{name} 澄清 进展 更正 业绩 合同" if is_core else f"{name} 公告 合同 投资 业绩"
        )
        news_query = (
            f"{name} 传闻 澄清 订单 研报" if is_core else f"{name} 算力 业务 订单 互动易"
        )
        t_start = "2025-06-01" if is_core else "2026-01-01"
        n_size = 10 if is_core else 6
        m_size = 12 if is_core else 6

        try:
            resp = _call_mcp_with_retry(
                ds_client,
                "search_notice",
                {"query": notice_query, "time_start": t_start, "time_end": "2026-12-02", "size": n_size},
            )
            for row in _extract_mcp_text_items(resp, "notice"):
                if "公告标题" not in row:
                    continue
                t, cname = _match_ticker(row.get("公告标题", ""), row.get("公告片段内容", ""), code)
                txt = row.get("公告片段内容", "")
                _add_doc(
                    ticker=t,
                    company_name=cname,
                    source_channel="ifind_notice",
                    publisher="交易所公告",
                    title=row.get("公告标题", ""),
                    content_text=txt,
                    url="",
                    disclose_time=_normalize_date_to_utc(row.get("日期")),
                    is_excerpt=("节选" in txt or "省略" in txt or True),
                    title_only=False,
                    slot_hints=[],
                    license_note="同花顺 iFinD MCP 公开披露公告片段；仅作事件抽取与证据索引",
                )
        except Exception as exc:
            fetch_errors.append({"stage": "search_notice", "ticker": code, "error": str(exc)})
        time.sleep(0.2)

        try:
            resp = _call_mcp_with_retry(
                ds_client,
                "search_news",
                {"query": news_query, "time_start": t_start, "time_end": "2026-12-02", "size": m_size},
            )
            for row in _extract_mcp_text_items(resp, "news"):
                if "资讯标题" not in row:
                    continue
                t, cname = _match_ticker(row.get("资讯标题", ""), row.get("资讯内容", ""), code)
                url = row.get("URL", "")
                txt = row.get("资讯内容", "")
                is_qa = ("互动易" in txt) or ("e互动" in txt) or ("投资者提问" in txt)
                _add_doc(
                    ticker=t,
                    company_name=cname,
                    source_channel="ifind_qa" if is_qa else "ifind_news",
                    publisher=_infer_publisher(url, "财经媒体"),
                    title=row.get("资讯标题", ""),
                    content_text=txt,
                    url=url,
                    disclose_time=_normalize_date_to_utc(row.get("日期")),
                    is_excerpt=("节选" in txt or "省略" in txt),
                    title_only=False,
                    slot_hints=[],
                    license_note="同花顺 iFinD MCP 财经资讯片段；标明来源与原始链接，不作全文商业转载",
                )
        except Exception as exc:
            fetch_errors.append({"stage": "search_news", "ticker": code, "error": str(exc)})
        time.sleep(0.2)

    # 2. 专项补充查询（精准覆盖 12 槽位与核心链条）
    special_notices: list[tuple[str, dict[str, Any], str, list[str]]] = [
        ("300209.SZ", {"query": "行云科技 前期会计差错更正 更正公告", "time_start": "2025-01-01", "time_end": "2026-12-02", "size": 8}, "300209.SZ", ["slot_2_correction"]),
        ("300476.SZ", {"query": "胜宏科技 利润分配预案 更正公告", "time_start": "2024-01-01", "time_end": "2026-12-02", "size": 6}, "300476.SZ", ["slot_2_correction"]),
        ("000887.SZ", {"query": "中鼎股份 腾讯云 战略合作 框架协议", "time_start": "2026-01-01", "time_end": "2026-12-02", "size": 6}, "000887.SZ", ["slot_4_scope"]),
        ("300209.SZ", {"query": "行云科技 150.82亿 算力 订单 澄清 进展", "time_start": "2026-07-01", "time_end": "2026-12-02", "size": 8}, "300209.SZ", ["slot_1_flip", "slot_4_scope"]),
        ("300308.SZ", {"query": "中际旭创 Investor Subscription Shares H股", "time_start": "2025-01-01", "time_end": "2026-12-02", "size": 8}, "300308.SZ", ["slot_9_english"]),
        ("300308.SZ", {"query": "NVIDIA Form 10-Q data center revenue", "time_start": "2026-01-01", "time_end": "2026-12-02", "size": 4}, "300308.SZ", ["slot_9_english"]),
    ]
    for fallback_code, args, _, hints in special_notices:
        try:
            resp = _call_mcp_with_retry(ds_client, "search_notice", args)
            for row in _extract_mcp_text_items(resp, "notice"):
                if "公告标题" not in row:
                    continue
                t, cname = _match_ticker(row.get("公告标题", ""), row.get("公告片段内容", ""), fallback_code)
                txt = row.get("公告片段内容", "")
                _add_doc(
                    ticker=t,
                    company_name=cname,
                    source_channel="ifind_notice",
                    publisher="交易所公告",
                    title=row.get("公告标题", ""),
                    content_text=txt,
                    url="",
                    disclose_time=_normalize_date_to_utc(row.get("日期")),
                    is_excerpt=("节选" in txt or "省略" in txt or True),
                    title_only=False,
                    slot_hints=hints,
                    license_note="同花顺 iFinD MCP 公开披露公告片段",
                )
        except Exception as exc:
            fetch_errors.append({"stage": "special_notice", "query": args["query"], "error": str(exc)})
        time.sleep(0.2)

    special_news: list[tuple[str, dict[str, Any], list[str]]] = [
        ("300209.SZ", {"query": "行云科技 算力卡 海关 传闻 澄清", "time_start": "2026-08-01", "time_end": "2026-10-15", "size": 15}, ["slot_1_flip", "slot_10_reprint", "slot_11_rewrite"]),
        ("300476.SZ", {"query": "胜宏科技 传闻 澄清 订单 PCB", "time_start": "2026-07-01", "time_end": "2026-09-01", "size": 15}, ["slot_1_flip", "slot_10_reprint", "slot_11_rewrite"]),
        ("002281.SZ", {"query": "光迅科技 停工 物料短缺 澄清", "time_start": "2026-10-20", "time_end": "2026-12-02", "size": 12}, ["slot_1_flip", "slot_10_reprint"]),
        ("000887.SZ", {"query": "中鼎股份 腾讯云 框架协议 涨停", "time_start": "2026-08-01", "time_end": "2026-10-01", "size": 12}, ["slot_4_scope", "slot_6_clickbait"]),
        ("300308.SZ", {"query": "光模块 算力 PCB 互动易 投资者提问 回复", "time_start": "2026-01-01", "time_end": "2026-12-02", "size": 15}, []),
        ("603019.SH", {"query": "中科曙光 算力 研报 东吴 华泰 中信", "time_start": "2026-01-01", "time_end": "2026-12-02", "size": 10}, []),
    ]
    for fallback_code, args, hints in special_news:
        try:
            resp = _call_mcp_with_retry(ds_client, "search_news", args)
            for row in _extract_mcp_text_items(resp, "news"):
                if "资讯标题" not in row:
                    continue
                t, cname = _match_ticker(row.get("资讯标题", ""), row.get("资讯内容", ""), fallback_code)
                url = row.get("URL", "")
                txt = row.get("资讯内容", "")
                is_qa = ("互动易" in txt) or ("e互动" in txt) or ("投资者提问" in txt)
                _add_doc(
                    ticker=t,
                    company_name=cname,
                    source_channel="ifind_qa" if is_qa else "ifind_news",
                    publisher=_infer_publisher(url, "财经媒体"),
                    title=row.get("资讯标题", ""),
                    content_text=txt,
                    url=url,
                    disclose_time=_normalize_date_to_utc(row.get("日期")),
                    is_excerpt=("节选" in txt or "省略" in txt),
                    title_only=False,
                    slot_hints=hints,
                    license_note="同花顺 iFinD MCP 财经资讯片段",
                )
        except Exception as exc:
            fetch_errors.append({"stage": "special_news", "query": args["query"], "error": str(exc)})
        time.sleep(0.2)

    # 3. kuaicha 结构化公告列表：补充官方 PDF URL 与真实“仅标题”样本（槽位 8）
    for item in WATCHLIST[:6]:
        try:
            resp = _call_mcp_with_retry(
                kuaicha_client,
                "kuaicha_tool_call",
                {
                    "tool_id": "basic_get_search_notice",
                    "params_to_tool": json.dumps(
                        {
                            "stockCode": item["code6"],
                            "startDate": "2026-01-01",
                            "endDate": "2026-12-02",
                            "pageNum": 1,
                            "pageSize": 3,
                        }
                    ),
                },
            )
            outer = json.loads(resp["result"]["content"][0]["text"])
            raw = (outer.get("data") or {}).get("data", {}).get("raw", "{}")
            recs = (json.loads(raw).get("rows") or {}).get("recordList") or []
            for rec in recs[:2]:
                title = rec.get("showTitle") or rec.get("searchTitleExact") or ""
                pdf_url = rec.get("url") or rec.get("noticeUrl") or ""
                _add_doc(
                    ticker=item["thscode"],
                    company_name=item["name"],
                    source_channel="kuaicha_notice_meta",
                    publisher=rec.get("allPlate") or "交易所公告",
                    title=title,
                    content_text="",
                    url=pdf_url,
                    disclose_time=_normalize_date_to_utc(rec.get("declareDate")),
                    is_excerpt=False,
                    title_only=True,
                    slot_hints=["slot_8_title_only"],
                    license_note="同花顺快查企业库公告元数据（仅标题+官方PDF链接，无正文文本）",
                )
        except Exception as exc:
            fetch_errors.append({"stage": "kuaicha_notice_meta", "ticker": item["thscode"], "error": str(exc)})
        time.sleep(0.2)

    return raw_docs, fetch_errors


def _build_12_slots(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _find(pred: Any, limit: int = 5) -> list[str]:
        return [d["doc_id"] for d in docs if pred(d)][:limit]

    slots = [
        {
            "slot": 1,
            "name": "主翻转链：传闻 E5 → 否认 E1 → 研报/进展",
            "doc_ids": _find(
                lambda d: d["ticker"] == "300209.SZ"
                and any(k in d["title"] + d["content_text"] for k in ("澄清", "进展", "小作文", "扣留", "不实")),
                8,
            ),
            "notes": "行云科技算力卡传闻(2026-08-11) → 澄清公告临2026-110(2026-08-12) → 澄清进展公告临2026-115(2026-09-08)",
        },
        {
            "slot": 2,
            "name": "更正链：首次公告 E1 → 更正公告 E1",
            "doc_ids": _find(lambda d: "更正" in d["title"] or "更正" in d["content_text"][:150], 6),
            "notes": "行云科技前期会计差错更正/三季报更正、胜宏科技利润分配预案更正",
        },
        {
            "slot": 3,
            "name": "冲突链：两条高可信披露口径/数据差异",
            "doc_ids": _find(
                lambda d: d["ticker"] in ("300209.SZ", "000887.SZ", "002792.SZ")
                and ("更正" in d["title"] or "差异" in d["content_text"] or "不属实" in d["content_text"] or "框架" in d["content_text"]),
                6,
            ),
            "notes": "差错更正前后数值对比 + 通宇通讯传闻测算2000亿vs公告澄清口径",
        },
        {
            "slot": 4,
            "name": "金额口径：框架/预测口径 vs 落地/在手口径",
            "doc_ids": _find(
                lambda d: any(k in d["title"] + d["content_text"] for k in ("框架", "150.82", "2,000亿", "尚无实质落地")),
                6,
            ),
            "notes": "中鼎股份腾讯云框架协议（无实质落地金额）vs 行云科技150.82亿元3-5年长单口径",
        },
        {
            "slot": 5,
            "name": "旧闻重发：历史传闻或过时报道被重新包装/时间戳跨度大",
            "doc_ids": _find(
                lambda d: "19700122" in d["url"] or "澄清事项的进展" in d["title"] or ("2025" in str(d["disclose_time"]) and d["source_channel"] != "kuaicha_notice_meta"),
                6,
            ),
            "notes": "包含旧期公告与部分站点URL日期标记异常(19700122)及进展回溯材料",
        },
        {
            "slot": 6,
            "name": "标题党：夸张标题与正文事实受限",
            "doc_ids": _find(
                lambda d: any(k in d["title"] for k in ("牛股", "涨停", "纸上合作", "紧急", "暴涨", "深夜")),
                6,
            ),
            "notes": "如“纸上合作让中鼎股份两连板”“5倍算力大牛股紧急澄清”与正文“仅框架无实质落地”对照",
        },
        {
            "slot": 7,
            "name": "实体歧义：简称撞车",
            "doc_ids": _find(lambda d: d["ticker"] in ("603019.SH", "300209.SZ", "002792.SZ"), 6),
            "notes": "中科曙光(“曙光”与曙光股份撞车)、通宇通讯关联子公司“佳贤通信”、行云科技别名消歧",
        },
        {
            "slot": 8,
            "name": "仅标题：无正文文本，仅含标题与PDF链接",
            "doc_ids": _find(lambda d: d["title_only"] is True, 6),
            "notes": "来自 kuaicha basic_get_search_notice 的真实交易所公告元数据（无正文纯文本）",
        },
        {
            "slot": 9,
            "name": "英文材料：未处理边界",
            "doc_ids": _find(lambda d: d["language"] == "en", 6),
            "notes": "中际旭创英文增资协议片段或英文披露材料，展示 language=en 未处理标记",
        },
        {
            "slot": 10,
            "name": "转载矩阵：同一事件多平台报道/转载不升权",
            "doc_ids": _find(
                lambda d: d["ticker"] == "300476.SZ" and d["source_channel"] == "ifind_news",
                8,
            ),
            "notes": "胜宏科技澄清事件在财联社/东财/凤凰/天眼查等多站点传播，验证簇去重与不升权",
        },
        {
            "slot": 11,
            "name": "媒体改写：同一公告被多家媒体改写",
            "doc_ids": _find(
                lambda d: d["ticker"] == "002281.SZ" and d["source_channel"] == "ifind_news",
                8,
            ),
            "notes": "光迅科技2026-11-04澄清公告被新浪/集微网/同花顺/百度百家号改写报道",
        },
        {
            "slot": 12,
            "name": "人工合并：预留同一事件拆出/合并测试样本",
            "doc_ids": _find(lambda d: d["ticker"] == "300209.SZ", 5),
            "notes": "行云科技传闻+澄清+进展+业绩预告组合，供 Batch 3 人工合并重跑保护测试",
        },
    ]
    for s in slots:
        s["covered"] = len(s["doc_ids"]) > 0
        s["count"] = len(s["doc_ids"])
    return slots


def _build_gold_seed(docs: list[dict[str, Any]]) -> dict[str, Any]:
    def _pick(ticker: str, keyword: str, limit: int = 5) -> list[str]:
        return [
            d["doc_id"]
            for d in docs
            if d["ticker"] == ticker and (keyword in d["title"] or keyword in d["content_text"])
        ][:limit]

    chains = [
        {
            "chain_id": "seed_chain_01",
            "title": "行云科技：算力卡海关扣留传闻 → 官方澄清(150.82亿在手订单) → 进展公告",
            "primary_ticker": "300209.SZ",
            "expected_state_flow": ["pending", "denied", "confirmed"],
            "doc_ids": list(dict.fromkeys(_pick("300209.SZ", "澄清", 6) + _pick("300209.SZ", "传言", 2))),
        },
        {
            "chain_id": "seed_chain_02",
            "title": "胜宏科技：核心客户砍单负面传闻 → 官方澄清 → 多媒跟进",
            "primary_ticker": "300476.SZ",
            "expected_state_flow": ["pending", "denied"],
            "doc_ids": _pick("300476.SZ", "澄清", 6),
        },
        {
            "chain_id": "seed_chain_03",
            "title": "光迅科技：物料短缺及停工传闻 → 官方澄清生产正常",
            "primary_ticker": "002281.SZ",
            "expected_state_flow": ["pending", "denied"],
            "doc_ids": _pick("002281.SZ", "澄清", 6),
        },
        {
            "chain_id": "seed_chain_04",
            "title": "中鼎股份：腾讯云战略合作框架协议澄清（无实质落地金额）",
            "primary_ticker": "000887.SZ",
            "expected_state_flow": ["pending", "corroborated"],
            "doc_ids": _pick("000887.SZ", "腾讯", 6),
        },
        {
            "chain_id": "seed_chain_05",
            "title": "行云科技/胜宏科技：历史公告与前期会计差错更正链",
            "primary_ticker": "300209.SZ",
            "expected_state_flow": ["confirmed", "corrected"],
            "doc_ids": [d["doc_id"] for d in docs if "更正" in d["title"]][:6],
        },
    ]
    return {
        "version": "gold_seed_v1",
        "human_confirmed": False,
        "note": "仅作 Batch 1 初始候选演示链种子，尚未经过人工逐条标注冻结，不得冒充最终 ground truth。",
        "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "chains": chains,
    }


def _build_fault_samples() -> dict[str, Any]:
    return {
        "version": "fault_samples_v1",
        "profiles": {
            "SOURCE_TIMEOUT": {
                "source": "ifind_mcp",
                "code": "SOURCE_TIMEOUT",
                "message": "数据未获取：iFinD MCP 请求超时（模拟 30s 超时）",
                "retryable": True,
                "expected_ui": "健康条红色告警 + 详情显示“数据未获取：iFinD MCP”",
            },
            "SOURCE_EMPTY_DEGRADED": {
                "source": "fuyao_prices",
                "code": "SOURCE_EMPTY",
                "http_status": 200,
                "upstream_meta": {"degraded": True, "reason": "upstream_empty_bucket"},
                "expected_fetch_status": "partial",
            },
            "LLM_INVALID_JSON": {
                "task": "claim_extract",
                "code": "LLM_INVALID_OUTPUT",
                "raw_output": "```json\n{broken_json: [1, 2\n```",
                "expected_degraded": True,
            },
            "LLM_TIMEOUT": {
                "task": "merge_judge",
                "code": "LLM_TIMEOUT",
                "expected_degraded": True,
                "expected_banner": "AI 判定不可用，当前为规则结果",
            },
            "SPAN_INVALID": {
                "task": "claim_extract",
                "code": "SPAN_INVALID",
                "content_text": "公司否认算力卡被扣留传闻。",
                "bad_claim": {"quote": "公司确认新增订单500亿元", "span_start": 0, "span_end": 12},
                "expected_action": "drop_claim_and_audit",
            },
            "NUMBER_CHECK_FAILED": {
                "task": "summary",
                "code": "NUMBER_CHECK_FAILED",
                "hallucinated_summary": "公司预计2027年营收突破999亿元，建议买入。",
                "expected_fallback": "数据不足，暂不合成结论",
            },
        },
    }


def main() -> int:
    skip_fuyao = "--skip-fuyao" in sys.argv[1:]
    settings = load_settings()
    fixtures_dir = REPO_ROOT / "data" / "fixtures"
    gold_dir = REPO_ROOT / "data" / "gold"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    gold_dir.mkdir(parents=True, exist_ok=True)

    # 1. Watchlist
    (fixtures_dir / "watchlist.json").write_text(
        json.dumps({"theme": "AI算力/光模块与PCB硬件链", "count": len(WATCHLIST), "items": WATCHLIST}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 2. 扶摇行情与财务快照
    snapshots_path = fixtures_dir / "market_snapshots.json"
    if skip_fuyao and snapshots_path.is_file():
        print("[freeze] 1/4 复用已冻结的扶摇行情与财务快照...")
        snapshots = json.loads(snapshots_path.read_text(encoding="utf-8"))
    else:
        print("[freeze] 1/4 拉取扶摇 20 家标的行情与财务快照...")
        snapshots = _fetch_fuyao_snapshots(settings.hithink_finance_api_key)
        snapshots_path.write_text(
            json.dumps(snapshots, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"[freeze] 扶摇完成: daily_ok={snapshots['summary']['daily_ok']}/20, fin_ok={snapshots['summary']['financials_ok']}/20")

    # 3. iFinD MCP 文档抓取与冻结
    print("[freeze] 2/4 拉取 iFinD MCP 公告/新闻/互动易/仅标题样本...")
    docs, fetch_errors = _collect_ifind_docs()
    raw_docs_path = fixtures_dir / "raw_docs.jsonl"
    raw_docs_path.write_text(
        "\n".join(json.dumps(d, ensure_ascii=False) for d in docs) + "\n",
        encoding="utf-8",
    )

    # 4. Fault samples & Gold seed & Manifest
    print("[freeze] 3/4 生成故障样本、gold_seed 与 12 槽位 manifest...")
    (fixtures_dir / "fault_samples.json").write_text(
        json.dumps(_build_fault_samples(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    gold_seed = _build_gold_seed(docs)
    (gold_dir / "gold_seed.json").write_text(
        json.dumps(gold_seed, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    slots = _build_12_slots(docs)
    channel_counts = dict(Counter(d["source_channel"] for d in docs))
    ticker_counts = dict(Counter(d["ticker"] for d in docs))
    lang_counts = dict(Counter(d["language"] for d in docs))
    title_only_count = sum(1 for d in docs if d["title_only"])

    manifest = {
        "manifest_version": "fixtures_v1.0",
        "theme": "方案 A：AI 算力 / 光模块与 PCB 硬件链",
        "frozen_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stats": {
            "total_docs": len(docs),
            "by_channel": channel_counts,
            "by_language": lang_counts,
            "title_only_docs": title_only_count,
            "by_ticker": ticker_counts,
            "fuyao_summary": snapshots["summary"],
            "fetch_errors_count": len(fetch_errors),
        },
        "fetch_errors": fetch_errors,
        "slots_coverage": slots,
        "files": {
            "watchlist": "data/fixtures/watchlist.json",
            "raw_docs": "data/fixtures/raw_docs.jsonl",
            "market_snapshots": "data/fixtures/market_snapshots.json",
            "fault_samples": "data/fixtures/fault_samples.json",
            "gold_seed": "data/gold/gold_seed.json",
        },
        "raw_docs_sha256": hashlib.sha256(raw_docs_path.read_bytes()).hexdigest(),
    }
    (fixtures_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"[freeze] 4/4 完成！总文档数={len(docs)}，渠道={channel_counts}，语言={lang_counts}，仅标题={title_only_count}，抓取错误={len(fetch_errors)}")
    for s in slots:
        print(f"  Slot {s['slot']:02d} ({'OK' if s['covered'] else 'MISS'}, n={s['count']}): {s['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
