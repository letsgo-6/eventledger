"""EventLedger 统一环境变量加载与启动强校验模块。

所有服务统一通过本模块读取密钥与数据库连接配置，禁止在业务代码中硬编码密钥。
若必填环境变量缺失或为空白，启动时将立即抛出 MissingEnvError 并明确提示缺失的变量名。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit, urlunsplit

REQUIRED_ENV_VARS: tuple[str, ...] = (
    "HITHINK_FINANCE_API_KEY",
    "IFIND_MCP_KEY",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "DATABASE_URL",
)

# config.py 位于 <repo_root>/services/pipeline/app/config.py
DEFAULT_ENV_FILE: Path = Path(__file__).resolve().parents[3] / ".env"

_INLINE_COMMENT_RE = re.compile(r"\s+#.*$")


class MissingEnvError(RuntimeError):
    """当必填环境变量缺失或为空时抛出的异常。"""

    def __init__(self, missing_vars: list[str], env_file: Path) -> None:
        self.missing_vars = list(missing_vars)
        self.env_file = env_file
        vars_text = ", ".join(self.missing_vars)
        message = (
            f"启动失败：缺少必填环境变量 [{vars_text}]。"
            f"请在系统环境变量或 {env_file} 中填写这些变量后再启动（禁止使用空字符串继续运行）。"
        )
        super().__init__(message)


def mask_secret(value: str) -> str:
    """对密钥做脱敏展示，避免日志或控制台泄露明文。"""
    stripped = value.strip()
    if not stripped:
        return "<empty>"
    if len(stripped) <= 8:
        return f"{stripped[0]}***{stripped[-1]}" if len(stripped) >= 4 else "***"
    return f"{stripped[:4]}...{stripped[-4:]} (len={len(stripped)})"


def mask_database_url(url: str) -> str:
    """隐藏数据库连接字符串中的密码部分。"""
    stripped = url.strip()
    if not stripped:
        return "<empty>"
    try:
        parsed = urlsplit(stripped)
        if not parsed.scheme or not parsed.netloc:
            return mask_secret(stripped)

        if parsed.password is None:
            return stripped

        username = parsed.username or ""
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port_part = f":{parsed.port}" if parsed.port is not None else ""
        auth_part = f"{username}:***@" if username else "***@"
        masked_netloc = f"{auth_part}{host}{port_part}"
        return urlunsplit((parsed.scheme, masked_netloc, parsed.path, parsed.query, parsed.fragment))
    except ValueError:
        return "<invalid-database-url>"


@dataclass(frozen=True)
class Settings:
    """已校验的应用配置对象。"""

    hithink_finance_api_key: str
    ifind_mcp_key: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    database_url: str
    fuyao_base_url: str = "https://fuyao.aicubes.cn"
    ifind_mcp_url: str = ""

    def __repr__(self) -> str:
        return (
            "Settings("
            f"hithink_finance_api_key={mask_secret(self.hithink_finance_api_key)!r}, "
            f"ifind_mcp_key={mask_secret(self.ifind_mcp_key)!r}, "
            f"llm_api_key={mask_secret(self.llm_api_key)!r}, "
            f"llm_base_url={self.llm_base_url!r}, "
            f"llm_model={self.llm_model!r}, "
            f"database_url={mask_database_url(self.database_url)!r}, "
            f"fuyao_base_url={self.fuyao_base_url!r}, "
            f"ifind_mcp_url={self.ifind_mcp_url!r}"
            ")"
        )


def _strip_quotes_and_comment(raw_value: str) -> str:
    """解析 dotenv 等号右侧值，支持引号包裹与未加引号的行内注释。"""
    stripped = raw_value.strip()
    if not stripped:
        return ""

    quote = stripped[0]
    if quote in ('"', "'"):
        escaped = False
        chars: list[str] = []
        for idx in range(1, len(stripped)):
            ch = stripped[idx]
            if escaped:
                chars.append(ch)
                escaped = False
                continue
            if quote == '"' and ch == "\\":
                escaped = True
                continue
            if ch == quote:
                return "".join(chars).strip()
            chars.append(ch)
        # 引号未闭合时退回去除首引号后的文本
        return stripped[1:].strip()

    # 未加引号：移除空白后的 # 行内注释
    if stripped.startswith("#"):
        return ""
    return _INLINE_COMMENT_RE.sub("", stripped).strip()


def _parse_dotenv(env_path: Path) -> dict[str, str]:
    """使用标准库解析 .env 文件，返回键值对映射。"""
    if not env_path.is_file():
        return {}

    parsed: dict[str, str] = {}
    content = env_path.read_text(encoding="utf-8-sig")
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue

        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        parsed[key] = _strip_quotes_and_comment(raw_value)
    return parsed


def load_settings(
    env_file: Path | None = None,
    *,
    required_vars: tuple[str, ...] = REQUIRED_ENV_VARS,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """加载并强校验所有必填环境变量。

    优先级：进程环境变量（非空） > .env 文件中的配置。
    若任意必填项未配置或为空字符串，立即抛出 MissingEnvError。
    """
    target_env_file = (env_file or DEFAULT_ENV_FILE).resolve()
    dotenv_values = _parse_dotenv(target_env_file)
    active_env: Mapping[str, str] = os.environ if environ is None else environ

    demo_raw = (active_env.get("DEMO_MODE") or dotenv_values.get("DEMO_MODE") or "").strip().lower()
    demo_mode = demo_raw in ("1", "true", "yes", "on")

    merged: dict[str, str] = {}
    for var_name in required_vars:
        env_val = active_env.get(var_name)
        if env_val is not None and env_val.strip() != "":
            merged[var_name] = env_val.strip()
            continue

        file_val = dotenv_values.get(var_name, "")
        merged[var_name] = file_val.strip()

    if demo_mode and required_vars == REQUIRED_ENV_VARS:
        merged.setdefault("HITHINK_FINANCE_API_KEY", "")
        if not merged["HITHINK_FINANCE_API_KEY"]:
            merged["HITHINK_FINANCE_API_KEY"] = "demo-offline-mode"
        if not merged.get("IFIND_MCP_KEY"):
            merged["IFIND_MCP_KEY"] = "demo-offline-mode"
        if not merged.get("LLM_API_KEY"):
            merged["LLM_API_KEY"] = "demo-offline-mode"
        if not merged.get("LLM_BASE_URL"):
            merged["LLM_BASE_URL"] = "offline://demo-cache"
        if not merged.get("LLM_MODEL"):
            merged["LLM_MODEL"] = "deepseek-chat"

    missing_vars = [name for name in required_vars if not merged.get(name)]
    if missing_vars:
        raise MissingEnvError(missing_vars=missing_vars, env_file=target_env_file)

    fuyao_url = (
        (active_env.get("FUYAO_BASE_URL") or "").strip()
        or dotenv_values.get("FUYAO_BASE_URL", "").strip()
        or "https://fuyao.aicubes.cn"
    )
    ifind_url = (
        (active_env.get("IFIND_MCP_URL") or "").strip()
        or dotenv_values.get("IFIND_MCP_URL", "").strip()
    )

    return Settings(
        hithink_finance_api_key=merged["HITHINK_FINANCE_API_KEY"],
        ifind_mcp_key=merged["IFIND_MCP_KEY"],
        llm_api_key=merged["LLM_API_KEY"],
        llm_base_url=merged["LLM_BASE_URL"],
        llm_model=merged["LLM_MODEL"],
        database_url=merged["DATABASE_URL"],
        fuyao_base_url=fuyao_url,
        ifind_mcp_url=ifind_url,
    )


MANAGED_RELOAD_KEYS: tuple[str, ...] = (
    "DATABASE_URL",
    "DATABASE_URL_READONLY",
    "PIPELINE_BASE_URL",
    "PIPELINE_API_TOKEN",
    "DEMO_MODE",
    "FAULT_PROFILE",
    "APP_TIMEZONE",
    "HITHINK_FINANCE_API_KEY",
    "FUYAO_BASE_URL",
    "IFIND_MCP_KEY",
    "IFIND_MCP_URL",
    "LLM_PROVIDER",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
)


def reload_runtime_env(
    env_file: Path | None = None,
    *,
    managed_keys: tuple[str, ...] = MANAGED_RELOAD_KEYS,
    environ: dict[str, str] | None = None,
) -> dict[str, str]:
    """从 .env 重新同步受管环境变量到进程环境，返回脱敏摘要。"""
    target_env_file = (env_file or DEFAULT_ENV_FILE).resolve()
    dotenv_values = _parse_dotenv(target_env_file)
    target_env: dict[str, str] = os.environ if environ is None else environ  # type: ignore[assignment]

    summary: dict[str, str] = {}
    for key in managed_keys:
        val = dotenv_values.get(key, "").strip()
        if val:
            target_env[key] = val
        else:
            target_env.pop(key, None)

        if key in ("DATABASE_URL", "DATABASE_URL_READONLY"):
            summary[key] = mask_database_url(val) if val else "<empty>"
        elif "KEY" in key or "TOKEN" in key:
            summary[key] = mask_secret(val) if val else "<empty>"
        else:
            summary[key] = val or "<empty>"
    return summary


def _main() -> int:
    """命令行自检入口：验证 .env 与系统环境变量是否就绪。"""
    try:
        settings = load_settings()
    except MissingEnvError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        print(
            "缺失变量列表: " + ", ".join(exc.missing_vars),
            file=sys.stderr,
        )
        return 1

    print("[OK] 环境变量校验通过（已脱敏展示）：")
    print(f"  HITHINK_FINANCE_API_KEY = {mask_secret(settings.hithink_finance_api_key)}")
    print(f"  IFIND_MCP_KEY           = {mask_secret(settings.ifind_mcp_key)}")
    print(f"  LLM_API_KEY             = {mask_secret(settings.llm_api_key)}")
    print(f"  LLM_BASE_URL            = {settings.llm_base_url}")
    print(f"  LLM_MODEL               = {settings.llm_model}")
    print(f"  DATABASE_URL            = {mask_database_url(settings.database_url)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
