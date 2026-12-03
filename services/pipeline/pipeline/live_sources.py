"""外部实时数据源在线检索与标准化模块（v2.3）。

提供对已认证 iFinD MCP（hexin-ifind-ds-mcp）与同花顺扶摇行情 REST API 的在线封装：
1. StreamableHttpMcpClient：线程安全、带显式超时控制的 Streamable HTTP MCP 客户端；
2. resolve_query_target：识别任意 A 股代码或公司简称并抽提检索关键词；
3. search_live_ifind_intel：并行检索公司公告（search_notice）与新闻资讯（search_news），
   自动完成来源识别、UTC 时间规范化、Unicode Span 定位与 E1–E5 证据定级；
4. fetch_live_fuyao_market：实时拉取扶摇前复权日线行情并计算区间变动；
5. log_live_fetch_status：将每次在线接口状态写入 fetch_status_log，确保降级可见。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import load_settings
from rules.span import locate_quote_span
from rules.tier_and_guard import compute_evidence_tier

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = REPO_ROOT / "docs" / "ifind-mcp-config.json"
FUYAO_BASE_URL = "https://fuyao.aicubes.cn"

_THSCODE_RE = re.compile(r"(?<!\d)(\d{6})\.(SH|SZ|BJ)(?!\w)", re.IGNORECASE)
_CODE6_RE = re.compile(r"(?<!\d)(60\d{4}|68\d{4}|00\d{4}|30\d{4}|83\d{4}|87\d{4}|92\d{4}|43\d{4})(?!\d)")
_AMOUNT_HINT_RE = re.compile(r"\d[\d,.]*\s*(?:亿元|万元|%|元)")

KNOWN_EXTERNAL_STOCKS: dict[str, tuple[str, str]] = {
    "贵州茅台": ("600519.SH", "贵州茅台"),
    "茅台": ("600519.SH", "贵州茅台"),
    "宁德时代": ("300750.SZ", "宁德时代"),
    "宁王": ("300750.SZ", "宁德时代"),
    "比亚迪": ("002594.SZ", "比亚迪"),
    "中芯国际": ("688981.SH", "中芯国际"),
    "立讯精密": ("002475.SZ", "立讯精密"),
    "紫光股份": ("000938.SZ", "紫光股份"),
    "海康威视": ("002415.SZ", "海康威视"),
    "招商银行": ("600036.SH", "招商银行"),
    "中国平安": ("601318.SH", "中国平安"),
    "五粮液": ("000858.SZ", "五粮液"),
    "药明康德": ("603259.SH", "药明康德"),
    "迈瑞医疗": ("300760.SZ", "迈瑞医疗"),
    "科大讯飞": ("002230.SZ", "科大讯飞"),
    "金山办公": ("688111.SH", "金山办公"),
    "北方华创": ("002371.SZ", "北方华创"),
    "韦尔股份": ("603501.SH", "韦尔股份"),
    "中信证券": ("600030.SH", "中信证券"),
    "东方财富": ("300059.SZ", "东方财富"),
    "同花顺": ("300033.SZ", "同花顺"),
    "长江电力": ("600900.SH", "长江电力"),
    "中国移动": ("600941.SH", "中国移动"),
    "格力电器": ("000651.SZ", "格力电器"),
    "美的集团": ("000333.SZ", "美的集团"),
    "赛力斯": ("601127.SH", "赛力斯"),
    "三花智控": ("002050.SZ", "三花智控"),
    "万华化学": ("600309.SH", "万华化学"),
    "隆基绿能": ("601012.SH", "隆基绿能"),
    "恒瑞医药": ("600276.SH", "恒瑞医药"),
    "拓维信息": ("002261.SZ", "拓维信息"),
    "高新发展": ("000628.SZ", "高新发展"),
}

NON_A_SHARE_COMPANIES: tuple[str, ...] = ("阿里巴巴", "腾讯", "腾讯控股", "百度", "美团", "英伟达", "微软", "苹果", "特斯拉")

LIVE_SEARCH_INTENT_VERBS: tuple[str, ...] = (
    "公告",
    "资讯",
    "新闻",
    "消息",
    "传闻",
    "澄清",
    "行情",
    "股价",
    "走势",
    "近况",
    "动态",
    "事件",
    "查一下",
    "查询",
    "拉取",
    "核验",
    "怎么样",
    "发生了什么",
    "业绩",
    "研报",
)

DOMAIN_PUBLISHER_MAP: dict[str, str] = {
    "cls.cn": "财联社",
    "finance.sina.com.cn": "新浪财经",
    "eastmoney.com": "东方财富",
    "caifuhao.eastmoney.com": "东方财富财富号",
    "10jqka.com.cn": "同花顺财经",
    "stock.10jqka.com.cn": "同花顺财经",
    "news.10jqka.com.cn": "同花顺财经",
    "stockstar.com": "证券之星",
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
    "cninfo.com.cn": "巨潮资讯网",
}

_QUERY_STOPWORDS: tuple[str, ...] = (
    "帮我",
    "请帮我",
    "请你",
    "请",
    "查一下",
    "查一查",
    "查询",
    "搜索",
    "检索",
    "实时拉取",
    "实时查",
    "联网查",
    "调api",
    "调接口",
    "ifind",
    "扶摇",
    "最近的",
    "最新的",
    "最新",
    "近期",
    "最近",
    "和",
    "与",
    "以及",
    "的",
    "公告",
    "资讯",
    "新闻",
    "行情",
    "表现",
    "情况",
    "一下",
)


def _infer_suffix_from_code6(code6: str) -> str:
    if code6.startswith(("60", "68", "90")):
        return f"{code6}.SH"
    if code6.startswith(("43", "83", "87", "92")):
        return f"{code6}.BJ"
    return f"{code6}.SZ"


def _normalize_thscode(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().upper()
    m = _THSCODE_RE.search(s)
    if m:
        return f"{m.group(1)}.{m.group(2).upper()}"
    m6 = _CODE6_RE.search(s)
    if m6:
        return _infer_suffix_from_code6(m6.group(1))
    return None


def _infer_publisher(url: str, default_pub: str) -> str:
    if not url:
        return default_pub
    host = (urlparse(url).hostname or "").lower()
    for domain, label in DOMAIN_PUBLISHER_MAP.items():
        if host == domain or host.endswith("." + domain):
            return label
    return host or default_pub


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
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?", s):
        base = s.replace(" ", "T")
        if len(base) == 16:
            base += ":00"
        return f"{base}+08:00"
    return None


def _clean_search_keyword(raw_query: str, company_name: str | None = None) -> str:
    if company_name:
        return company_name
    txt = re.sub(r"[，。？！、：；,.?!\"'“”()（）\[\]]+", " ", raw_query).strip()
    for w in _QUERY_STOPWORDS:
        txt = re.sub(re.escape(w), " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt or raw_query.strip()[:28]


def resolve_query_target(
    query: str,
    explicit_thscode: str | None = None,
) -> dict[str, Any]:
    """从用户输入中解析标的代码、公司名称、规范检索关键词及是否具有查资讯意图。"""
    clean_q = (query or "").strip()
    norm_code = _normalize_thscode(explicit_thscode) or _normalize_thscode(clean_q)
    company_name: str | None = None
    matched_known_external = False

    # 先按长度降序匹配内置库外映射
    for alias in sorted(KNOWN_EXTERNAL_STOCKS.keys(), key=len, reverse=True):
        if alias in clean_q:
            mapped_code, mapped_name = KNOWN_EXTERNAL_STOCKS[alias]
            if not norm_code:
                norm_code = mapped_code
            company_name = mapped_name
            matched_known_external = True
            break

    # 若仅给出代码未给名称，反向查找已知简称
    if norm_code and not company_name:
        for _, (m_code, m_name) in KNOWN_EXTERNAL_STOCKS.items():
            if m_code == norm_code:
                company_name = m_name
                break

    if not company_name:
        for non_a in NON_A_SHARE_COMPANIES:
            if non_a in clean_q:
                company_name = non_a
                matched_known_external = True
                break

    keyword = _clean_search_keyword(clean_q, company_name)
    has_live_intent = any(v in clean_q.lower() for v in LIVE_SEARCH_INTENT_VERBS)

    return {
        "thscode": norm_code,
        "company_name": company_name,
        "search_keyword": keyword,
        "matched_known_external": matched_known_external or bool(norm_code),
        "has_live_intent": has_live_intent,
    }


def _parse_sse_json_messages(raw_text: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    data_lines: list[str] = []

    def _flush() -> None:
        if not data_lines:
            return
        payload_text = "\n".join(data_lines).strip()
        data_lines.clear()
        if not payload_text or payload_text == "[DONE]":
            return
        try:
            obj = json.loads(payload_text)
        except json.JSONDecodeError:
            return
        if isinstance(obj, dict):
            messages.append(obj)
        elif isinstance(obj, list):
            messages.extend(item for item in obj if isinstance(item, dict))

    for line in raw_text.splitlines():
        if line == "":
            _flush()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    _flush()
    return messages


class StreamableHttpMcpClient:
    """轻量 Streamable HTTP MCP 客户端（每实例独立会话状态，支持并发隔离）。"""

    def __init__(self, url: str, headers: dict[str, str], timeout_sec: float = 12.0) -> None:
        self.url = url
        self.base_headers = dict(headers)
        self.timeout_sec = timeout_sec
        self.session_id: str | None = None
        self._next_id = 1

    def _post(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any] | None]:
        req_headers = {
            **self.base_headers,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "EventLedger-LiveAgent/2.3",
        }
        if self.session_id:
            req_headers["Mcp-Session-Id"] = self.session_id

        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(self.url, data=body_bytes, headers=req_headers, method="POST")
        try:
            with urlopen(req, timeout=self.timeout_sec) as resp:
                status = resp.getcode()
                sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
                if sid:
                    self.session_id = sid
                content_type = (resp.headers.get("Content-Type") or "").lower()
                raw_text = resp.read().decode("utf-8", errors="replace").strip()
        except HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"MCP HTTP {exc.code}: {err_body[:240]}") from exc
        except URLError as exc:
            raise RuntimeError(f"MCP 网络请求失败: {exc.reason}") from exc

        if not raw_text:
            return status, None

        if "text/event-stream" in content_type or raw_text.startswith("event:") or raw_text.startswith("data:"):
            msgs = _parse_sse_json_messages(raw_text)
            if not msgs:
                raise RuntimeError(f"无法解析 SSE 响应: {raw_text[:200]}")
            req_id = payload.get("id")
            if req_id is not None:
                for msg in msgs:
                    if msg.get("id") == req_id:
                        return status, msg
            return status, msgs[-1]

        parsed = json.loads(raw_text)
        if isinstance(parsed, list):
            req_id = payload.get("id")
            for item in parsed:
                if isinstance(item, dict) and item.get("id") == req_id:
                    return status, item
            return status, parsed[-1] if parsed else None
        return status, parsed

    def initialize(self) -> dict[str, Any] | None:
        req_id = self._next_id
        self._next_id += 1
        _, resp = self._post(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "event-ledger-live", "version": "2.3.0"},
                },
            }
        )
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        return resp

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        req_id = self._next_id
        self._next_id += 1
        _, resp = self._post(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        return resp


def _build_ifind_client(
    server_name: str = "hexin-ifind-ds-mcp",
    *,
    timeout_sec: float = 12.0,
) -> StreamableHttpMcpClient:
    settings = load_settings()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    servers = config.get("mcpServers", {})
    if server_name not in servers:
        raise KeyError(f"未找到 MCP 服务配置: {server_name}")
    cfg = servers[server_name]
    raw_headers = cfg.get("headers", {})
    headers = {
        k: (v.replace("${IFIND_MCP_KEY}", settings.ifind_mcp_key) if isinstance(v, str) else str(v))
        for k, v in raw_headers.items()
    }
    target_url = settings.ifind_mcp_url.strip() or cfg["url"]
    return StreamableHttpMcpClient(url=target_url, headers=headers, timeout_sec=timeout_sec)


def _extract_mcp_text_items(resp: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    if not resp:
        return []
    result = resp.get("result") or {}
    if result.get("isError"):
        raise RuntimeError(f"MCP 工具返回错误: {str(result)[:200]}")
    content = result.get("content") or []
    if not content:
        return []
    raw_text = content[0].get("text") or ""
    if not raw_text.strip():
        return []
    outer = json.loads(raw_text)
    data_field = outer.get("data")
    if key == "notice":
        if isinstance(data_field, str):
            return json.loads(data_field)
        if isinstance(data_field, list):
            return data_field
    if key == "news":
        if isinstance(data_field, dict) and isinstance(data_field.get("data"), str):
            return json.loads(data_field["data"])
        if isinstance(data_field, list):
            return data_field
    return []


def _pick_quote_and_span(title: str, content_text: str) -> tuple[str, int, int, str]:
    """从正文中选择有信息量的首句并生成精确 Unicode Span。"""
    source_for_span = content_text.strip() or title.strip()
    if not source_for_span:
        return "", 0, 0, ""

    # 切分句段，避开过短无意义落款
    segs = [s.strip() for s in re.split(r"[。\n；;]+", source_for_span) if len(s.strip()) >= 8]
    cand_quote = segs[0][:140] if segs else source_for_span[:120]
    loc = locate_quote_span(source_for_span, cand_quote)
    if loc:
        ss, se, exact_q = loc
        return exact_q, ss, se, source_for_span
    fallback = source_for_span[: min(100, len(source_for_span))]
    return fallback, 0, len(fallback), source_for_span


def search_live_ifind_intel(
    query: str,
    *,
    thscode: str | None = None,
    notice_size: int = 4,
    news_size: int = 5,
    timeout_sec: float = 12.0,
    fault_profile: str | None = None,
) -> dict[str, Any]:
    """在线并行调用 hexin-ifind-ds-mcp 拉取公司公告与新闻资讯。"""
    t0 = time.perf_counter()
    active_fault = (fault_profile or "").strip().upper()
    target = resolve_query_target(query, explicit_thscode=thscode)
    settings = load_settings()

    if active_fault in ("SOURCE_TIMEOUT", "SOURCE_EMPTY_DEGRADED"):
        return {
            "ok": False,
            "degraded": True,
            "degraded_reason": active_fault,
            "query": query,
            "target": target,
            "items": [],
            "notice_count": 0,
            "news_count": 0,
            "latency_ms": int((time.perf_counter() - t0) * 1000),
            "errors": [f"注入故障 {active_fault}：iFinD MCP 在线检索已降级"],
        }

    if not settings.ifind_mcp_key.strip() or settings.ifind_mcp_key == "demo-offline-mode":
        return {
            "ok": False,
            "degraded": True,
            "degraded_reason": "IFIND_OFFLINE_MODE",
            "query": query,
            "target": target,
            "items": [],
            "notice_count": 0,
            "news_count": 0,
            "latency_ms": int((time.perf_counter() - t0) * 1000),
            "errors": ["当前为离线演示密钥（demo-offline-mode），未发起外网 iFinD MCP 调用"],
        }

    now_dt = datetime.now(UTC) + timedelta(hours=8)
    start_str = (now_dt - timedelta(days=180)).strftime("%Y-%m-%d")
    end_str = now_dt.strftime("%Y-%m-%d")
    kw = target["search_keyword"]

    def _fetch_notices() -> list[dict[str, Any]]:
        c = _build_ifind_client(timeout_sec=timeout_sec)
        c.initialize()
        resp = c.call_tool(
            "search_notice",
            {"query": kw, "time_start": start_str, "time_end": end_str, "size": notice_size},
        )
        return _extract_mcp_text_items(resp, "notice")

    def _fetch_news() -> list[dict[str, Any]]:
        c = _build_ifind_client(timeout_sec=timeout_sec)
        c.initialize()
        resp = c.call_tool(
            "search_news",
            {"query": kw, "time_start": start_str, "time_end": end_str, "size": news_size},
        )
        return _extract_mcp_text_items(resp, "news")

    notice_rows: list[dict[str, Any]] = []
    news_rows: list[dict[str, Any]] = []
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_notice = pool.submit(_fetch_notices)
        fut_news = pool.submit(_fetch_news)
        try:
            notice_rows = fut_notice.result(timeout=timeout_sec + 2.0)
        except Exception as exc:
            errors.append(f"search_notice: {exc}")
        try:
            news_rows = fut_news.result(timeout=timeout_sec + 2.0)
        except Exception as exc:
            errors.append(f"search_news: {exc}")

    items: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    inferred_code = target["thscode"]
    inferred_name = target["company_name"]

    def _push_item(
        *,
        source_channel: str,
        publisher: str,
        title: str,
        content_text: str,
        url: str,
        disclose_time: str | None,
    ) -> None:
        nonlocal inferred_code, inferred_name
        clean_title = (title or "").strip()
        clean_body = (content_text or "").strip()
        if not clean_title and not clean_body:
            return
        dedup = hashlib.sha1(f"{source_channel}:{clean_title}:{clean_body[:160]}".encode("utf-8")).hexdigest()
        if dedup in seen_hashes:
            return
        seen_hashes.add(dedup)

        combined = f"{clean_title}\n{clean_body[:400]}"
        item_code = _normalize_thscode(combined) or inferred_code
        if item_code and not inferred_code:
            inferred_code = item_code

        exact_q, ss, se, source_for_span = _pick_quote_and_span(clean_title, clean_body)
        has_quant = bool(_AMOUNT_HINT_RE.search(combined))
        tier = (
            compute_evidence_tier(
                source_channel=source_channel,
                publisher=publisher,
                title=clean_title,
                content_text=source_for_span,
                title_only=(not bool(clean_body)),
                language="zh",
                has_quant=has_quant,
            )
            or ("E2" if source_channel == "ifind_notice" else "E4")
        )
        items.append(
            {
                "item_id": f"live_ifind_{dedup[:10]}",
                "source_channel": source_channel,
                "publisher": publisher,
                "title": clean_title or source_for_span[:40],
                "content_text": source_for_span,
                "url": url,
                "disclose_time": disclose_time,
                "evidence_tier": tier,
                "quote": exact_q,
                "span_start": ss,
                "span_end": se,
                "thscode": item_code,
                "company_name": inferred_name or target["search_keyword"],
            }
        )

    for row in notice_rows:
        if not isinstance(row, dict) or "公告标题" not in row:
            continue
        _push_item(
            source_channel="ifind_notice",
            publisher="交易所公告 (iFinD)",
            title=str(row.get("公告标题") or ""),
            content_text=str(row.get("公告片段内容") or ""),
            url="",
            disclose_time=_normalize_date_to_utc(row.get("日期")),
        )

    for row in news_rows:
        if not isinstance(row, dict) or "资讯标题" not in row:
            continue
        url_val = str(row.get("URL") or "").strip()
        _push_item(
            source_channel="ifind_news",
            publisher=_infer_publisher(url_val, "财经资讯 (iFinD)"),
            title=str(row.get("资讯标题") or ""),
            content_text=str(row.get("资讯内容") or ""),
            url=url_val,
            disclose_time=_normalize_date_to_utc(row.get("日期") or row.get("发布时间")),
        )

    # 若从返回公告标题抽出了更好听的公司名且之前为空，做一个轻量补全
    if inferred_code and not target["thscode"]:
        target["thscode"] = inferred_code

    notice_cnt = sum(1 for x in items if x["source_channel"] == "ifind_notice")
    news_cnt = sum(1 for x in items if x["source_channel"] == "ifind_news")
    degraded = len(errors) > 0 and len(items) == 0

    return {
        "ok": not degraded,
        "degraded": degraded or len(errors) > 0,
        "degraded_reason": "; ".join(errors) if errors else None,
        "query": query,
        "target": target,
        "items": items,
        "notice_count": notice_cnt,
        "news_count": news_cnt,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "errors": errors,
    }


def fetch_live_fuyao_market(
    thscode: str | None,
    *,
    company_name: str | None = None,
    days: int = 45,
    timeout_sec: float = 8.0,
    fault_profile: str | None = None,
) -> dict[str, Any]:
    """实时调用同花顺扶摇 API 获取前复权日线行情（仅客观数据展示）。"""
    active_fault = (fault_profile or "").strip().upper()
    disclaimer = "行情仅供参考，不构成投资建议"
    norm_code = _normalize_thscode(thscode)

    if active_fault in ("SOURCE_TIMEOUT", "SOURCE_EMPTY_DEGRADED"):
        return {
            "status": "degraded",
            "thscode": norm_code,
            "company_name": company_name,
            "latest_date": None,
            "latest_close": None,
            "window_return_pct": None,
            "bars_count": 0,
            "bars": [],
            "disclaimer": disclaimer,
            "error": f"注入故障 {active_fault}：扶摇行情拉取降级",
        }

    if not norm_code:
        return {
            "status": "unavailable",
            "thscode": None,
            "company_name": company_name,
            "latest_date": None,
            "latest_close": None,
            "window_return_pct": None,
            "bars_count": 0,
            "bars": [],
            "disclaimer": disclaimer,
            "error": "未匹配到 A 股证券代码，跳过扶摇行情查询",
        }

    settings = load_settings()
    if not settings.hithink_finance_api_key.strip() or settings.hithink_finance_api_key == "demo-offline-mode":
        return {
            "status": "degraded",
            "thscode": norm_code,
            "company_name": company_name,
            "latest_date": None,
            "latest_close": None,
            "window_return_pct": None,
            "bars_count": 0,
            "bars": [],
            "disclaimer": disclaimer,
            "error": "离线演示模式，跳过在线扶摇行情接口",
        }

    fuyao_base = (settings.fuyao_base_url or FUYAO_BASE_URL).strip().rstrip("/")
    now_dt = datetime.now(UTC)
    end_ms = int(now_dt.timestamp() * 1000)
    start_ms = int((now_dt - timedelta(days=max(days, 14))).timestamp() * 1000)
    url = (
        f"{fuyao_base}/api/a-share/prices/historical"
        f"?thscode={norm_code}&interval=1d&start={start_ms}&end={end_ms}&adjust=forward"
    )
    req = Request(
        url,
        headers={
            "X-api-key": settings.hithink_finance_api_key,
            "Accept": "application/json",
            "User-Agent": "EventLedger-LiveAgent/2.3",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            payload = json.loads(raw)
        if payload.get("code") != 0:
            raise RuntimeError(f"fuyao code={payload.get('code')} msg={payload.get('msg')}")
        raw_bars = (payload.get("data") or {}).get("item") or []
        bars = [
            {
                "trade_date": datetime.fromtimestamp(int(b["date_ms"]) / 1000, tz=UTC).astimezone(
                    timezone(timedelta(hours=8))
                ).strftime("%Y-%m-%d")
                if "date_ms" in b
                else "",
                "close_price": float(b["close_price"]) if b.get("close_price") is not None else None,
                "volume": float(b["volume"]) if b.get("volume") is not None else None,
            }
            for b in raw_bars[-15:]
            if isinstance(b, dict)
        ]
        valid_closes = [b["close_price"] for b in bars if b["close_price"] is not None]
        if not valid_closes:
            return {
                "status": "degraded",
                "thscode": norm_code,
                "company_name": company_name,
                "latest_date": None,
                "latest_close": None,
                "window_return_pct": None,
                "bars_count": 0,
                "bars": [],
                "disclaimer": disclaimer,
                "error": "扶摇接口返回空日线数组",
            }
        latest_close = round(valid_closes[-1], 2)
        first_close = valid_closes[0]
        ret_pct = round(((latest_close - first_close) / first_close) * 100, 2) if first_close else None
        return {
            "status": "ok",
            "thscode": norm_code,
            "company_name": company_name,
            "latest_date": bars[-1]["trade_date"],
            "latest_close": latest_close,
            "window_return_pct": ret_pct,
            "bars_count": len(bars),
            "bars": bars,
            "disclaimer": disclaimer,
            "error": None,
        }
    except Exception as exc:
        return {
            "status": "degraded",
            "thscode": norm_code,
            "company_name": company_name,
            "latest_date": None,
            "latest_close": None,
            "window_return_pct": None,
            "bars_count": 0,
            "bars": [],
            "disclaimer": disclaimer,
            "error": f"扶摇接口调用异常: {exc}",
        }


def log_live_fetch_status(
    session: Session,
    *,
    run_id: str,
    source_name: str,
    target_key: str,
    ok: bool,
    record_count: int,
    http_status: int = 200,
    error_code: str | None = None,
    error_message: str | None = None,
) -> None:
    """将实时在线工具调用结果写入 fetch_status_log（降级显式可见）。"""
    session.execute(
        text(
            """
            INSERT INTO fetch_status_log (
                run_id, source_name, target_key, fetch_status, http_status,
                record_count, error_code, error_message, upstream_meta
            ) VALUES (
                :rid, :src, :tkey, :fst, :hst,
                :rcnt, :ec, :em, CAST(:meta AS jsonb)
            )
            """
        ),
        {
            "rid": run_id,
            "src": source_name,
            "tkey": target_key[:64],
            "fst": "ok" if ok else "failed",
            "hst": http_status if ok else (504 if http_status == 200 else http_status),
            "rcnt": int(record_count),
            "ec": error_code,
            "em": (error_message or "")[:400] if error_message else None,
            "meta": json.dumps({"live_agent": True}, ensure_ascii=False),
        },
    )
