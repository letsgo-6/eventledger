"""扶摇（Fuyao）REST API 最小探活脚本。

仅使用 Python 标准库与 app.config.load_settings 读取环境变量中的密钥，
请求 1 条日线行情与 1 份利润表财务数据，并将完整原始 JSON 保存至 samples/ 目录。
禁止打印或写入任何 API Key。
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[3]
PIPELINE_ROOT = REPO_ROOT / "services" / "pipeline"
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from app.config import load_settings  # noqa: E402

FUYAO_BASE_URL = "https://fuyao.aicubes.cn"

PROBES: tuple[tuple[str, str, str], ...] = (
    (
        "fuyao_daily",
        "/api/a-share/prices/historical?thscode=600519.SH&interval=1d&start=1735660800000&end=1751299200000&adjust=forward",
        "samples/fuyao_daily_600519.json",
    ),
    (
        "fuyao_financials",
        "/api/a-share/financials/income-statements?thscode=600519.SH&period=annual&limit=3",
        "samples/fuyao_financials_600519.json",
    ),
)


def fetch_json(url: str, api_key: str, timeout_sec: float = 20.0) -> tuple[int, dict[str, Any]]:
    """发起 GET 请求并解析 JSON 响应。"""
    req = Request(
        url,
        headers={
            "X-api-key": api_key,
            "Accept": "application/json",
            "User-Agent": "EventLedger-Probe/1.0",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=timeout_sec) as resp:
            status = resp.getcode()
            raw = resp.read().decode("utf-8")
            return status, json.loads(raw)
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = {"raw_error": body[:500]}
        return exc.code, payload
    except URLError as exc:
        raise RuntimeError(f"网络请求失败 ({url}): {exc.reason}") from exc


def main() -> int:
    settings = load_settings()
    samples_dir = REPO_ROOT / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)

    all_ok = True
    for name, path_and_query, rel_output in PROBES:
        url = f"{FUYAO_BASE_URL}{path_and_query}"
        status, payload = fetch_json(url, settings.hithink_finance_api_key)

        out_path = REPO_ROOT / rel_output
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        biz_code = payload.get("code")
        biz_msg = payload.get("message")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        items = data.get("item") if isinstance(data.get("item"), list) else []
        first_keys = list(items[0].keys()) if items and isinstance(items[0], dict) else []

        print(f"[{name}] HTTP={status} code={biz_code} message={biz_msg} items={len(items)} saved={rel_output}")
        if first_keys:
            print(f"  first_item_keys={first_keys}")

        if status != 200 or biz_code != 0 or not items:
            all_ok = False

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
