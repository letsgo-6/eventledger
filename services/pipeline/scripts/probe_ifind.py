"""iFinD MCP (Streamable HTTP) 最小探活脚本。

从 docs/ifind-mcp-config.json 读取服务配置，并使用 app.config.load_settings() 中的
IFIND_MCP_KEY 在内存中替换 ${IFIND_MCP_KEY} 占位符。
禁止打印或写入任何密钥或 Authorization 请求头。
"""

from __future__ import annotations

import argparse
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

CONFIG_PATH = REPO_ROOT / "docs" / "ifind-mcp-config.json"


def _parse_sse_json_messages(raw_text: str) -> list[dict[str, Any]]:
    """从 SSE (text/event-stream) 响应中提取所有 JSON-RPC 消息。"""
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
    """基于 Python 标准库的轻量 Streamable HTTP MCP 客户端。"""

    def __init__(self, url: str, headers: dict[str, str], timeout_sec: float = 30.0) -> None:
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
            "User-Agent": "EventLedger-MCP-Probe/1.0",
        }
        if self.session_id:
            req_headers["Mcp-Session-Id"] = self.session_id

        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(self.url, data=body_bytes, headers=req_headers, method="POST")
        try:
            with urlopen(req, timeout=self.timeout_sec) as resp:
                status = resp.getcode()
                session_id = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
                if session_id:
                    self.session_id = session_id
                content_type = (resp.headers.get("Content-Type") or "").lower()
                raw_text = resp.read().decode("utf-8", errors="replace").strip()
        except HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"MCP HTTP 错误 {exc.code}: {err_body[:400]}") from exc
        except URLError as exc:
            raise RuntimeError(f"MCP 网络请求失败: {exc.reason}") from exc

        if not raw_text:
            return status, None

        if "text/event-stream" in content_type or raw_text.startswith("event:") or raw_text.startswith("data:"):
            msgs = _parse_sse_json_messages(raw_text)
            if not msgs:
                raise RuntimeError(f"无法解析 SSE 响应: {raw_text[:300]}")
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
                    "clientInfo": {"name": "event-ledger-probe", "version": "0.1.0"},
                },
            }
        )
        # 发送 initialized 通知（部分服务端返回 202 空体）
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        return resp

    def list_tools(self) -> dict[str, Any] | None:
        req_id = self._next_id
        self._next_id += 1
        _, resp = self._post({"jsonrpc": "2.0", "id": req_id, "method": "tools/list", "params": {}})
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


def load_server_client(server_name: str = "hexin-ifind-ds-mcp") -> StreamableHttpMcpClient:
    """加载指定 MCP server 配置，并从环境变量注入 IFIND_MCP_KEY。"""
    settings = load_settings()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    servers = config.get("mcpServers", {})
    if server_name not in servers:
        raise KeyError(f"未在 {CONFIG_PATH} 中找到 MCP 服务: {server_name}")

    server_cfg = servers[server_name]
    raw_headers = server_cfg.get("headers", {})
    resolved_headers = {
        k: (v.replace("${IFIND_MCP_KEY}", settings.ifind_mcp_key) if isinstance(v, str) else str(v))
        for k, v in raw_headers.items()
    }
    return StreamableHttpMcpClient(url=server_cfg["url"], headers=resolved_headers)


def _save_json(rel_path: str, payload: Any) -> Path:
    out_path = REPO_ROOT / rel_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="iFinD MCP Streamable HTTP 探活工具")
    parser.add_argument("--server", default="hexin-ifind-ds-mcp", help="mcpServers 中的服务名")
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="列出可用 MCP tools")
    list_parser.add_argument("--out", default="samples/ifind_mcp_tools.json", help="保存工具列表的相对路径")

    call_parser = subparsers.add_parser("call", help="调用指定 MCP tool")
    call_parser.add_argument("tool_name", help="工具名称")
    call_parser.add_argument("args_json", help="JSON 格式参数字符串")
    call_parser.add_argument("--out", required=True, help="保存响应 JSON 的相对路径")

    args = parser.parse_args()
    client = load_server_client(args.server)
    init_resp = client.initialize()
    server_info = ((init_resp or {}).get("result") or {}).get("serverInfo", {})
    print(f"[init] server={args.server} session={'yes' if client.session_id else 'no'} serverInfo={server_info}")

    if args.command == "list":
        resp = client.list_tools()
        _save_json(args.out, resp)
        tools = ((resp or {}).get("result") or {}).get("tools", [])
        print(f"[tools/list] count={len(tools)} saved={args.out}")
        for tool in tools:
            name = tool.get("name")
            desc = (tool.get("description") or "").replace("\n", " ")[:100]
            schema = tool.get("inputSchema") or {}
            props = list((schema.get("properties") or {}).keys())
            required = schema.get("required") or []
            print(f"  - {name} | req={required} | props={props} | {desc}")
        return 0

    if args.command == "call":
        tool_args = json.loads(args.args_json)
        resp = client.call_tool(args.tool_name, tool_args)
        _save_json(args.out, resp)
        is_error = bool(((resp or {}).get("result") or {}).get("isError")) or ("error" in (resp or {}))
        print(f"[tools/call] tool={args.tool_name} isError={is_error} saved={args.out}")
        return 1 if is_error else 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
